from datetime import timedelta
from urllib.parse import quote, urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core import signing
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import BooleanField, Case, Count, F, Q, Value, When
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from .emails import send_confirmation, send_report_notice
from .forms import (
    AccountForm,
    BloodRequestForm,
    DonationForm,
    DonorProfileForm,
    RegisterForm,
    ReportForm,
    SearchForm,
)
from .models import (
    COMPATIBLE_DONORS,
    BloodRequest,
    Donation,
    DonorProfile,
    Report,
    User,
    can_donate_to,
    create_confirmation,
    lock_user,
    rested_condition,
)
from .ratelimit import make_key, reserve


def home(request):
    ready = dict(
        DonorProfile.objects.listed().rested()
        .values_list('blood_group')
        .annotate(total=Count('pk'))
    )
    return render(request, 'donors/home.html', {
        'blood_groups': [(code, ready.get(code, 0)) for code, _ in DonorProfile.BLOOD_GROUP_CHOICES],
        'search_form': SearchForm(),
        'total_donations': Donation.objects.filter(donor__user__is_active=True).count(),
        'active_users': User.objects.filter(is_active=True, email_verified=True).count(),
        'visible_donors': DonorProfile.objects.listed().count(),
        'open_requests': BloodRequest.objects.active().select_related('requester')[:3],
        'open_request_count': BloodRequest.objects.active().count(),
    })


def search(request):
    today = timezone.localdate()
    form = SearchForm(request.GET or None)
    donors = DonorProfile.objects.listed().select_related('user').annotate(
        eligible_for_search=Case(
            When(rested_condition(today), then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        ),
        confirmations_today=Count(
            'confirmations',
            filter=Q(confirmations__date=today),
        ),
    ).order_by(
        '-eligible_for_search',
        F('last_donation_date').asc(nulls_first=True),
        'pk',
    )

    if not form.is_bound or form.is_valid():
        filters = form.cleaned_data if form.is_bound else {}
        blood_group = filters.get('blood_group')
        area = filters.get('area')
        query = filters.get('q')
        if blood_group and blood_group != 'ALL':
            if filters.get('compatible'):
                donors = donors.filter(blood_group__in=COMPATIBLE_DONORS[blood_group])
            else:
                donors = donors.filter(blood_group=blood_group)
        if area:
            donors = donors.filter(area=area)
        if query:
            donors = donors.filter(
                Q(user__full_name__icontains=query)
                | Q(department__icontains=query)
                | Q(area__icontains=query)
            )
    else:
        donors = donors.none()

    query_params = request.GET.copy()
    query_params.pop('page', None)
    page_obj = Paginator(donors, 20).get_page(request.GET.get('page'))
    return render(request, 'donors/search.html', {
        'search_form': form,
        'page_obj': page_obj,
        'query_string': query_params.urlencode(),
    })


@login_required
def confirm(request, donor_id):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not request.user.can_see_contacts:
        messages.error(request, 'Confirm your email first.')
        return redirect('dashboard')

    donor = get_object_or_404(DonorProfile.objects.listed(), pk=donor_id)
    try:
        create_confirmation(request.user, donor)
    except ValidationError as error:
        messages.error(request, ' '.join(error.messages))
    else:
        messages.success(request, 'Donor confirmation recorded.')
    next_url = request.POST.get('next')
    if url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect('search')


def register(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    form = RegisterForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        # Hash the password before the transaction, so the write lock is held only briefly.
        user = form.save(commit=False)
        try:
            with transaction.atomic():
                user.save()
        except IntegrityError:
            # The same sign-up arrived twice at once; checking again names the taken field.
            form = RegisterForm(request.POST)
            form.is_valid()
            return render(request, 'donors/register.html', {'form': form})
        login(request, user, backend='django.contrib.auth.backends.ModelBackend')
        if send_confirmation(request, user):
            messages.success(request, 'Your account has been created. Check your email to confirm it.')
        else:
            messages.error(request, "We couldn't send the email. Try again from your profile page.")
        return redirect('dashboard')
    return render(request, 'donors/register.html', {'form': form})


def confirm_email(request, token):
    try:
        data = signing.loads(token, salt='confirm-email', max_age=3 * 24 * 60 * 60)
    except (signing.BadSignature, TypeError, ValueError):
        return render(request, 'registration/confirm_email.html', {'expired': True})

    if not isinstance(data, dict):
        return render(request, 'registration/confirm_email.html', {'expired': True})

    try:
        user = User.objects.get(pk=data.get('user'))
    except (User.DoesNotExist, TypeError, ValueError):
        return render(request, 'registration/confirm_email.html', {'expired': True})

    if (
        not user.is_active
        or data.get('email') != user.email
        or user.email.rpartition('@')[2].lower() != settings.ALLOWED_EMAIL_DOMAIN
    ):
        return render(request, 'registration/confirm_email.html', {'expired': True})

    if user.email_verified:
        return redirect('login')

    if request.method == 'GET':
        return render(request, 'registration/confirm_email.html')
    if request.method != 'POST':
        return HttpResponseNotAllowed(['GET', 'POST'])

    user.email_verified = True
    user.save(update_fields=['email_verified'])
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    messages.success(request, 'Your email is confirmed.')
    return redirect('dashboard')


@login_required
def confirm_email_resend(request):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    key = make_key('confirm-email-resend', request.user.pk)
    if request.user.email_verified:
        messages.error(request, 'Your email is already confirmed.')
    elif not reserve(key, 3, 60 * 60):
        messages.error(request, 'You asked for a link recently. Try again in an hour.')
    elif send_confirmation(request, request.user):
        messages.success(request, 'A confirmation link has been sent to your email.')
    else:
        messages.error(request, "We couldn't send the email. Try again from your profile page.")
    return redirect('dashboard')


@login_required
def dashboard(request):
    try:
        donor = request.user.donor_profile
    except DonorProfile.DoesNotExist:
        donor = None

    profile_form = DonorProfileForm(instance=donor, user=request.user)
    donation_form = DonationForm(donor=donor) if donor else None

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'save_profile':
            with transaction.atomic():
                lock_user(request.user)
                donor = DonorProfile.objects.filter(user=request.user).first()
                profile_form = DonorProfileForm(
                    request.POST,
                    instance=donor,
                    user=request.user,
                )
                if profile_form.is_valid():
                    previous_donation = profile_form.cleaned_data.get('previous_donation')
                    donor = profile_form.save(commit=False)
                    donor.user = request.user
                    donor.health_answered_on = timezone.localdate()
                    donor.save()
                    if previous_donation:
                        Donation.objects.create(
                            donor=donor,
                            date=previous_donation,
                            location='Reported when joining',
                        )
                    messages.success(request, 'Your donor profile has been saved.')
                    return redirect('dashboard')
        elif action == 'record_donation':
            if donor is None:
                messages.error(request, 'Create a donor profile before recording a donation.')
                return redirect('dashboard')

            with transaction.atomic():
                donor = DonorProfile.objects.select_for_update().get(pk=donor.pk)
                donation_form = DonationForm(request.POST, donor=donor)
                if donation_form.is_valid():
                    donation = donation_form.save(commit=False)
                    donation.donor = donor
                    donation.save()
                    messages.success(request, 'Your donation has been recorded.')
                    return redirect('dashboard')
        elif action == 'remove_donation':
            donation_id = request.POST.get('donation_id', '')
            if not donation_id.isdecimal():
                raise Http404
            donation = get_object_or_404(Donation, pk=donation_id, donor=donor)
            donation.delete()
            messages.success(request, 'The donation entry has been removed.')
            return redirect('dashboard')
        elif action == 'toggle_visibility' and donor is not None:
            donor.is_hidden = not donor.is_hidden
            donor.save(update_fields=['is_hidden'])
            state = 'hidden' if donor.is_hidden else 'visible'
            messages.success(request, f'Your donor profile is now {state}.')
            return redirect('dashboard')

    donations = donor.donations.order_by('-date', '-pk') if donor else Donation.objects.none()
    donation_count = donations.count()
    if request.GET.get('history') != 'all':
        donations = donations[:10]
    matching_requests = (
        BloodRequest.objects.active().select_related('requester')
        # The compatibility table is for red cells; other components match the same group only.
        .filter(
            Q(blood_group=donor.blood_group)
            | Q(component=BloodRequest.WHOLE, blood_group__in=can_donate_to(donor.blood_group))
        )
        .exclude(requester=request.user)[:4]
        if donor and donor.is_fit else []
    )
    return render(request, 'donors/dashboard.html', {
        'profile_form': profile_form,
        'donation_form': donation_form,
        'donor': donor,
        'donations': donations,
        'donation_count': donation_count,
        'matching_requests': matching_requests,
        'my_requests': request.user.blood_requests.filter(status=BloodRequest.OPEN).select_related('requester'),
    })


@login_required
def account(request):
    if request.method not in ('GET', 'POST'):
        return HttpResponseNotAllowed(['GET', 'POST'])

    old_email = request.user.email
    form = AccountForm(request.POST or None, instance=request.user)
    if request.method == 'POST' and form.is_valid():
        user = form.save(commit=False)
        email_changed = user.email != old_email
        if email_changed:
            user.email_verified = False
        user.save()

        if not email_changed:
            messages.success(request, 'Your account details were saved.')
        else:
            key = make_key('confirm-email-resend', user.pk)
            if not reserve(key, 3, 60 * 60):
                messages.error(request, 'You asked for a link recently. Try again in an hour.')
            else:
                if send_confirmation(request, user):
                    messages.success(request, 'Your account details were saved. Check your new email to confirm it.')
                else:
                    messages.error(request, "We couldn't send the email. Try again from your profile page.")
        return redirect('account')

    return render(request, 'donors/account.html', {'form': form})


@login_required
def delete_account(request):
    if request.method == 'POST':
        user = request.user
        logout(request)
        user.delete()
        messages.success(request, 'Your account has been deleted.')
        return redirect('home')
    if request.method != 'GET':
        return HttpResponseNotAllowed(['GET', 'POST'])
    return render(request, 'donors/delete_confirm.html')


def request_list(request):
    blood_requests = BloodRequest.objects.active().select_related('requester')
    blood_group = request.GET.get('blood_group', '')
    if blood_group in COMPATIBLE_DONORS:
        blood_requests = blood_requests.filter(blood_group=blood_group)
    else:
        blood_group = ''
    blood_requests = blood_requests.order_by(
        'needed_by', F('needed_time').asc(nulls_last=True), '-created_at', '-pk',
    )
    return render(request, 'donors/request_list.html', {
        'blood_requests': Paginator(blood_requests, 20).get_page(request.GET.get('page')),
        'query_string': urlencode({'blood_group': blood_group}) if blood_group else '',
        'selected_group': blood_group,
        'blood_groups': [code for code, _ in DonorProfile.BLOOD_GROUP_CHOICES],
    })


def _report(request, target, back, **context):
    """Report form for one target, given as {'donor': ...} or {'blood_request': ...}."""
    if not request.user.can_see_contacts:
        messages.error(request, 'Confirm your email first.')
        return redirect('dashboard')

    form = ReportForm(request.POST or None, instance=Report(reporter=request.user, **target))
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            # Locking the reporter stops a double click from sending two reports.
            lock_user(request.user)
            if Report.objects.filter(
                reporter=request.user,
                created_at__date=timezone.localdate(),
                **target,
            ).exists():
                messages.error(request, 'You already reported this today.')
                return redirect(back)
            report = form.save()
        send_report_notice(request, report)
        messages.success(request, 'Report sent. A moderator will look at it.')
        return redirect(back)
    return render(request, 'donors/report_form.html', {'form': form, **context})


@login_required
def report_donor(request, donor_id):
    donor = get_object_or_404(DonorProfile.objects.listed().exclude(user=request.user), pk=donor_id)
    return _report(
        request,
        {'donor': donor},
        reverse('search'),
        heading='Report a donor',
        subject=donor.user.full_name,
    )


@login_required
def report_request(request, request_id):
    blood_request = get_object_or_404(
        BloodRequest.objects.filter(
            requester__is_active=True,
            requester__email_verified=True,
        ).exclude(requester=request.user),
        pk=request_id,
    )
    return _report(
        request,
        {'blood_request': blood_request},
        reverse('request_detail', args=[blood_request.pk]),
        heading='Report a request',
        subject=blood_request.summary,
    )


def request_detail(request, request_id):
    blood_request = get_object_or_404(
        BloodRequest.objects.select_related('requester'),
        pk=request_id,
        requester__is_active=True,
        requester__email_verified=True,
    )
    link = request.build_absolute_uri(reverse('request_detail', args=[blood_request.pk]))
    return render(request, 'donors/request_detail.html', {
        'blood_request': blood_request,
        'share_url': 'https://wa.me/?text=' + quote(f'{blood_request.summary} {link}', safe=''),
    })


@login_required
def request_create(request):
    if not request.user.can_see_contacts:
        messages.error(request, 'Confirm your email first.')
        return redirect('dashboard')

    form = BloodRequestForm(
        request.POST or None,
        user=request.user,
        initial={
            'contact_phone': request.user.phone,
            'needed_by': timezone.localdate(),
        },
    )
    if request.method == 'POST':
        with transaction.atomic():
            lock_user(request.user)
            if form.is_valid():
                blood_request = form.save(commit=False)
                blood_request.requester = request.user
                blood_request.save()
                messages.success(request, 'Your request is posted. Donors who match can now see it.')
                return redirect('request_detail', blood_request.pk)
    return render(request, 'donors/request_form.html', {'form': form})


@login_required
def request_edit(request, request_id):
    blood_request = get_object_or_404(
        BloodRequest,
        pk=request_id,
        requester=request.user,
        status=BloodRequest.OPEN,
    )
    if not request.user.can_see_contacts:
        messages.error(request, 'Confirm your email first.')
        return redirect('dashboard')

    form = BloodRequestForm(request.POST or None, instance=blood_request, user=request.user)
    if request.method == 'POST':
        with transaction.atomic():
            lock_user(request.user)
            if form.is_valid():
                form.save()
                messages.success(request, 'Your request is updated.')
                return redirect('request_detail', blood_request.pk)
    return render(request, 'donors/request_form.html', {'form': form, 'editing': True})


@login_required
def request_close(request, request_id):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    blood_request = get_object_or_404(
        BloodRequest,
        pk=request_id,
        requester=request.user,
        status=BloodRequest.OPEN,
    )
    status = request.POST.get('status')
    if status in {BloodRequest.FULFILLED, BloodRequest.CANCELLED}:
        blood_request.status = status
        blood_request.save(update_fields=['status'])
        messages.success(request, f'Request marked as {blood_request.get_status_display().lower()}.')
    else:
        messages.error(request, 'Choose whether the request was fulfilled or cancelled.')
    # Only the dashboard is an allowed return target, which avoids an open redirect.
    return redirect('dashboard' if request.POST.get('next') == 'dashboard' else 'request_list')
