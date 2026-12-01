from datetime import date, timedelta
import re

from django import forms
from django.conf import settings
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, UserCreationForm
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from .models import (
    DISTRICT_CHOICES,
    BloodRequest,
    DonorProfile,
    Donation,
    Report,
    User,
    years_ago,
)
from .ratelimit import client_ip, make_key, release, reserve


YES_NO_CHOICES = (
    ('yes', 'Yes'),
    ('no', 'No'),
)


class PhoneField(forms.CharField):
    def to_python(self, value):
        value = super().to_python(value)
        return re.sub(r'[\s()\-]', '', value)

    def widget_attrs(self, widget):
        attrs = super().widget_attrs(widget)
        attrs.pop('maxlength', None)
        return attrs


class SearchableListInput(forms.TextInput):
    """A text box that suggests matches while you type: the browser's datalist, no script."""

    input_type = 'search'

    def __init__(self, options, attrs=None):
        super().__init__(attrs)
        self.options = options

    def render(self, name, value, attrs=None, renderer=None):
        list_id = f'{name}-options'
        box = super().render(name, value, {**(attrs or {}), 'list': list_id}, renderer)
        options = format_html_join('', '<option value="{}"></option>', ((option,) for option in self.options))
        return box + format_html('<datalist id="{}">{}</datalist>', list_id, options)


class DistrictField(forms.CharField):
    """Accepts a district typed in any letter case and returns its listed spelling."""

    names = {value.lower(): value for value, _ in DISTRICT_CHOICES}

    def clean(self, value):
        value = super().clean(value)
        if value and value.lower() not in self.names:
            raise forms.ValidationError('Choose a district from the list.')
        return self.names.get(value.lower(), value)


class RateLimitMixin:
    def clean(self):
        username = str(self.cleaned_data.get('username', '')).strip().lower()
        ip_address = client_ip(self.request)
        user_key = make_key('login-user-ip', f'{username}:{ip_address}')
        ip_key = make_key('login-ip', ip_address)

        # shortcut: guessing from many different IP addresses is not limited.
        window = 15 * 60
        taken = []
        # The attempt is counted before the password is checked, so simultaneous guesses
        # cannot all pass the check first.
        for key, limit in ((user_key, 5), (ip_key, 100)):
            if not reserve(key, limit, window):
                for earlier in taken:
                    release(earlier, window)
                raise forms.ValidationError('Too many attempts. Try again in 15 minutes.')
            taken.append(key)

        cleaned_data = super().clean()  # a wrong password raises here and stays counted
        for key in taken:
            release(key, window)
        return cleaned_data


class LoginForm(RateLimitMixin, AuthenticationForm):
    pass


class AdminLoginForm(RateLimitMixin, AdminAuthenticationForm):
    pass


class RateLimitedPasswordResetForm(PasswordResetForm):
    def save(self, **kwargs):
        email = self.cleaned_data['email'].strip().lower()
        ip_address = client_ip(kwargs['request'])
        email_key = make_key('password-reset-email', email)
        ip_key = make_key('password-reset-ip', ip_address)

        if not reserve(email_key, 3, 60 * 60):
            return
        if not reserve(ip_key, 10, 60 * 60):
            release(email_key, 60 * 60)
            return
        return super().save(**kwargs)


class RegisterForm(UserCreationForm):
    username = None
    email = forms.EmailField(
        help_text='Use your university email address ending in @uap-bd.edu.',
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['uap_id'].widget.attrs.update({
            'autocomplete': 'username',
            'autocapitalize': 'none',
            'spellcheck': 'false',
        })
        self.fields['full_name'].widget.attrs.update({'autocomplete': 'name'})
        self.fields['phone'].widget.input_type = 'tel'
        self.fields['phone'].widget.attrs.update({
            'autocomplete': 'tel',
            'inputmode': 'tel',
        })

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        if email.rpartition('@')[2] != settings.ALLOWED_EMAIL_DOMAIN:
            raise forms.ValidationError(
                'Use your university email address ending in @uap-bd.edu.'
            )
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('This email address is already registered.')
        return email

    def clean_uap_id(self):
        uap_id = self.cleaned_data['uap_id']
        if User.objects.filter(uap_id__iexact=uap_id).exists():
            raise forms.ValidationError('This UAP ID is already registered.')
        return uap_id

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('uap_id', 'full_name', 'email', 'phone')
        field_classes = {'phone': PhoneField}


class AccountForm(forms.ModelForm):
    email = forms.EmailField(
        help_text='Use your university email address ending in @uap-bd.edu.',
    )

    class Meta:
        model = User
        fields = ('full_name', 'phone', 'email')
        field_classes = {'phone': PhoneField}
        widgets = {
            'phone': forms.TextInput(attrs={
                'type': 'tel',
                'autocomplete': 'tel',
                'inputmode': 'tel',
            }),
            'full_name': forms.TextInput(attrs={'autocomplete': 'name'}),
            'email': forms.EmailInput(attrs={'autocomplete': 'email'}),
        }

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        if email == self.instance.email.lower():
            return self.instance.email
        if email.rpartition('@')[2] != settings.ALLOWED_EMAIL_DOMAIN:
            raise forms.ValidationError(
                'Use your university email address ending in @uap-bd.edu.'
            )
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('This email address is already registered.')
        return email


class DonorProfileForm(forms.ModelForm):
    district = DistrictField(
        label='District',
        widget=SearchableListInput(
            [value for value, _ in DISTRICT_CHOICES],
            attrs={'autocomplete': 'off', 'autocapitalize': 'words', 'placeholder': 'Type to search'},
        ),
    )
    recent_procedure = forms.TypedChoiceField(
        label='Have you recently had a tattoo, piercing or surgery?',
        choices=YES_NO_CHOICES,
        coerce=lambda value: value == 'yes',
        widget=forms.RadioSelect,
    )
    blood_infection = forms.TypedChoiceField(
        label='Have you ever had hepatitis B, hepatitis C or HIV?',
        choices=YES_NO_CHOICES,
        coerce=lambda value: value == 'yes',
        widget=forms.RadioSelect,
    )
    consent = forms.BooleanField(
        label='I agree that my answers are stored to check whether I can donate.',
        required=True,
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        for field_name in ('recent_procedure', 'blood_infection'):
            self.fields[field_name].widget.attrs['aria-describedby'] = (
                f'id_{field_name}_helptext id_{field_name}_error'
            )
            if not self.instance.pk or self.instance.health_answered_on is None:
                self.initial[field_name] = ''
            else:
                self.initial[field_name] = 'yes' if getattr(self.instance, field_name) else 'no'
        for field_name in ('date_of_birth', 'sex', 'weight_kg', 'district', 'address'):
            self.fields[field_name].required = True
        if self.instance.pk is None:
            self.fields['previous_donation'] = forms.DateField(
                required=False,
                label='Last donation date (leave empty if never)',
                widget=forms.DateInput(attrs={'type': 'date'}),
            )
        # consent covers everything above it, so it comes last
        self.fields['consent'] = self.fields.pop('consent')

    class Meta:
        model = DonorProfile
        fields = (
            'blood_group',
            'department',
            'batch_name',
            'area',
            'date_of_birth',
            'sex',
            'weight_kg',
            'district',
            'address',
            'second_phone',
            'recent_procedure',
            'blood_infection',
        )
        labels = {'second_phone': 'Second phone (optional)'}
        field_classes = {'second_phone': PhoneField}
        widgets = {
            'date_of_birth': forms.DateInput(attrs={
                'type': 'date',
                'autocomplete': 'bday',
            }),
            'weight_kg': forms.NumberInput(attrs={'inputmode': 'numeric'}),
            'second_phone': forms.TextInput(attrs={
                'type': 'tel',
                'autocomplete': 'tel',
                'inputmode': 'tel',
            }),
        }

    def clean_date_of_birth(self):
        date_of_birth = self.cleaned_data['date_of_birth']
        today = timezone.localdate()
        if date_of_birth > today:
            raise forms.ValidationError('Date of birth cannot be in the future.')
        try:
            oldest_valid_date = today.replace(year=today.year - 100)
        except ValueError:
            oldest_valid_date = today.replace(year=today.year - 100, day=28)
        if date_of_birth < oldest_valid_date:
            raise forms.ValidationError('Date of birth cannot be more than 100 years ago.')
        return date_of_birth

    def clean_second_phone(self):
        second_phone = self.cleaned_data.get('second_phone')
        if second_phone and self.user:
            main_phone = self.fields['second_phone'].to_python(self.user.phone)
            if second_phone == main_phone:
                raise forms.ValidationError('Use a number different from your main phone.')
        return second_phone

    def clean(self):
        cleaned_data = super().clean()
        born = cleaned_data.get('date_of_birth')
        donated = cleaned_data.get('previous_donation')
        if born and donated and born > years_ago(donated, 18):
            self.add_error('previous_donation', 'You must have been 18 or older on that date.')
        return cleaned_data

    def clean_previous_donation(self):
        previous_donation = self.cleaned_data.get('previous_donation')
        if previous_donation is None:
            return previous_donation
        if previous_donation < date(2000, 1, 1):
            raise forms.ValidationError('Enter a date from 2000 onwards.')
        if previous_donation > timezone.localdate():
            raise forms.ValidationError('Last donation date cannot be in the future.')
        return previous_donation


class DonationForm(forms.ModelForm):
    def __init__(self, *args, donor, **kwargs):
        self.donor = donor
        super().__init__(*args, **kwargs)

    class Meta:
        model = Donation
        fields = ('date', 'location')
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}),
            'location': forms.TextInput(attrs={'autocapitalize': 'words'}),
        }

    def clean_date(self):
        donation_date = self.cleaned_data['date']
        today = timezone.localdate()

        if donation_date < date(2000, 1, 1):
            raise forms.ValidationError('Enter a date from 2000 onwards.')
        if donation_date > today:
            raise forms.ValidationError('Donation date cannot be in the future.')
        if not self.donor.is_rested:
            raise forms.ValidationError('Donation date is within your rest period.')
        if self.donor.date_of_birth and self.donor.date_of_birth > years_ago(donation_date, 18):
            raise forms.ValidationError('You must have been 18 or older on that date.')
        # older entries can be added, but never closer together than one rest period
        rest = timedelta(days=self.donor.rest_days)
        if self.donor.donations.filter(date__gt=donation_date - rest, date__lt=donation_date + rest).exists():
            raise forms.ValidationError('You already have a donation recorded within one rest period of that date.')

        return donation_date


class SearchForm(forms.Form):
    blood_group = forms.ChoiceField(
        choices=(('ALL', 'All blood groups'), *DonorProfile.BLOOD_GROUP_CHOICES),
        required=False,
        initial='ALL',
        widget=forms.RadioSelect,
    )
    area = forms.ChoiceField(
        choices=(('', 'All areas'), *DonorProfile.AREA_CHOICES),
        required=False,
    )
    q = forms.CharField(
        required=False,
        label='Name, department or area',
        widget=forms.SearchInput(attrs={'placeholder': 'e.g. CSE or Rahim', 'enterkeyhint': 'search'}),
    )
    compatible = forms.BooleanField(
        required=False,
        label='Include every compatible blood group',
    )


class ReportForm(forms.ModelForm):
    class Meta:
        model = Report
        fields = ('reason',)
        labels = {'reason': 'What is wrong?'}
        widgets = {'reason': forms.Textarea(attrs={'rows': 3, 'maxlength': 300})}


class BloodRequestForm(forms.ModelForm):
    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    class Meta:
        model = BloodRequest
        fields = ('blood_group', 'component', 'units', 'hospital', 'area', 'needed_by', 'needed_time', 'contact_phone', 'note')
        labels = {'note': 'Details (optional)', 'needed_time': 'Needed time (optional)'}
        help_texts = {'note': 'Only confirmed members see this.'}
        field_classes = {'contact_phone': PhoneField}
        widgets = {
            'blood_group': forms.RadioSelect,
            'needed_by': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'needed_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'contact_phone': forms.TextInput(attrs={
                'type': 'tel',
                'autocomplete': 'tel',
                'inputmode': 'tel',
            }),
            'units': forms.NumberInput(attrs={'inputmode': 'numeric'}),
            'hospital': forms.TextInput(attrs={
                'placeholder': 'e.g. Dhaka Medical College Hospital',
                'autocapitalize': 'words',
            }),
            'note': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'Patient condition, ward or bed number, best time to call',
            }),
        }

    def clean(self):
        cleaned_data = super().clean()
        needed_time = cleaned_data.get('needed_time')
        now = timezone.localtime()
        if needed_time and cleaned_data.get('needed_by') == now.date() and needed_time <= now.time():
            self.add_error('needed_time', 'That time has already passed.')
        fields = ('blood_group', 'component', 'hospital', 'needed_by')
        if self.user is None or any(field not in cleaned_data for field in fields):
            return cleaned_data

        active_requests = BloodRequest.objects.active().filter(requester=self.user)
        if self.instance.pk is not None:
            active_requests = active_requests.exclude(pk=self.instance.pk)

        if active_requests.count() >= 3:
            raise forms.ValidationError('You can have 3 open requests at a time.')

        if active_requests.filter(
            blood_group=cleaned_data['blood_group'],
            component=cleaned_data['component'],
            hospital__iexact=cleaned_data['hospital'],
            needed_by=cleaned_data['needed_by'],
        ).exists():
            raise forms.ValidationError('You already posted this request.')

        return cleaned_data

    def clean_needed_by(self):
        needed_by = self.cleaned_data['needed_by']
        today = timezone.localdate()
        if needed_by < today:
            raise forms.ValidationError('The date cannot be in the past.')
        if needed_by > today + timedelta(days=60):
            raise forms.ValidationError('Post requests for the next 60 days only.')
        return needed_by