import logging

from django.conf import settings
from django.core.mail import send_mail
from django.core import signing
from django.template.loader import render_to_string
from django.urls import reverse


logger = logging.getLogger(__name__)


def send_report_notice(request, report):
    if not settings.CONTACT_EMAIL:
        return
    try:
        link = request.build_absolute_uri(reverse('admin:donors_report_change', args=[report.pk]))
        send_mail(
            f'New report #{report.pk}',
            f'A member sent a report. Review it here:\n\n{link}',
            settings.DEFAULT_FROM_EMAIL,
            [settings.CONTACT_EMAIL],
        )
    except Exception:
        logger.exception('Failed to send the notice for report %s', report.pk)


def send_confirmation(request, user):
    try:
        token = signing.dumps(
            {'user': user.pk, 'email': user.email},
            salt='confirm-email',
        )
        confirm_url = request.build_absolute_uri(
            reverse('confirm_email', kwargs={'token': token})
        )
        subject = render_to_string(
            'registration/confirm_email_subject.txt',
            {'user': user},
        ).strip()
        body = render_to_string(
            'registration/confirm_email_body.txt',
            {'user': user, 'confirm_url': confirm_url},
        ).strip()
        return send_mail(
            subject,
            body,
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
        ) == 1
    except Exception:
        logger.exception('Failed to send confirmation email for user %s', user.pk)
        return False