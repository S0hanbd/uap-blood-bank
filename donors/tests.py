import hashlib
import os
import re
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from importlib import import_module
from unittest.mock import patch
from urllib.parse import quote

from django.apps import apps
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.tokens import default_token_generator
from django.core import mail, signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test import Client, RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .forms import AccountForm, DonationForm, DonorProfileForm, RegisterForm, SearchForm
from .models import Confirmation, Donation, DonorProfile, Report, User, create_confirmation
from .ratelimit import client_ip, make_key, over_limit, record, release, reserve


class SettingsSecurityTests(TestCase):
    def test_import_without_debug_or_secret_key_fails_closed(self):
        env = os.environ.copy()
        env.pop('DEBUG', None)
        env.pop('SECRET_KEY', None)
        result = subprocess.run(
            [sys.executable, '-c', 'import Bloodseream.settings'],
            capture_output=True,
            cwd=os.path.dirname(os.path.dirname(__file__)),
            env=env,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            'Set the SECRET_KEY environment variable when DEBUG is off.',
            result.stderr,
        )

    def test_import_without_database_configuration_fails_closed(self):
        env = os.environ.copy()
        env.update({'DEBUG': 'False', 'SECRET_KEY': 'test-secret-key'})
        env.pop('DATABASE_URL', None)
        env.pop('SQLITE_PATH', None)
        result = subprocess.run(
            [sys.executable, '-c', 'import Bloodseream.settings'],
            capture_output=True,
            cwd=os.path.dirname(os.path.dirname(__file__)),
            env=env,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            'Set DATABASE_URL or SQLITE_PATH when DEBUG is off.',
            result.stderr,
        )

    def test_import_without_email_host_fails_closed(self):
        env = os.environ.copy()
        env.update({
            'DEBUG': 'False',
            'SECRET_KEY': 'test-secret-key',
            'SQLITE_PATH': 'test.sqlite3',
            'CONTACT_EMAIL': 'contact@example.com',
        })
        env.pop('EMAIL_HOST', None)
        result = subprocess.run(
            [sys.executable, '-c', 'import Bloodseream.settings'],
            capture_output=True,
            cwd=os.path.dirname(os.path.dirname(__file__)),
            env=env,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Set EMAIL_HOST when DEBUG is off.', result.stderr)

    def test_import_without_contact_email_fails_closed(self):
        env = os.environ.copy()
        env.update({
            'DEBUG': 'False',
            'SECRET_KEY': 'test-secret-key',
            'SQLITE_PATH': 'test.sqlite3',
            'EMAIL_HOST': 'smtp.example.com',
        })
        env.pop('CONTACT_EMAIL', None)
        result = subprocess.run(
            [sys.executable, '-c', 'import Bloodseream.settings'],
            capture_output=True,
            cwd=os.path.dirname(os.path.dirname(__file__)),
            env=env,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Set CONTACT_EMAIL when DEBUG is off.', result.stderr)


class RateLimitTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_record_counts_until_the_limit(self):
        key = make_key('test', 'member-id')

        self.assertFalse(over_limit(key, 2))
        record(key, 60)
        self.assertFalse(over_limit(key, 2))
        record(key, 60)
        self.assertTrue(over_limit(key, 2))

    def test_later_records_keep_the_full_window(self):
        key = make_key('test', 'window')
        record(key, 15 * 60)
        record(key, 15 * 60)

        with connection.cursor() as cursor:
            cursor.execute('SELECT expires FROM django_cache WHERE cache_key = %s', [cache.make_key(key)])
            expires = str(cursor.fetchone()[0])
        left = datetime.fromisoformat(expires).replace(tzinfo=dt_timezone.utc) - timezone.now()
        self.assertGreater(left, timedelta(minutes=14))

    def test_key_uses_only_a_hash_of_secret_and_value(self):
        value = 'member@example.com'
        key = make_key('password-reset', value)
        digest = hashlib.sha256(f'{settings.SECRET_KEY}:{value}'.encode()).hexdigest()

        self.assertEqual(key, f'password-reset:{digest}')
        self.assertNotIn(settings.SECRET_KEY, key)
        self.assertNotIn(value, key)

    def test_client_ip_uses_remote_addr_unless_forwarded_ip_is_trusted(self):
        request = RequestFactory().get(
            '/',
            HTTP_X_FORWARDED_FOR='198.51.100.1, 203.0.113.7',
            REMOTE_ADDR='192.0.2.5',
        )

        with override_settings(TRUST_X_FORWARDED_FOR=False):
            self.assertEqual(client_ip(request), '192.0.2.5')
        with override_settings(TRUST_X_FORWARDED_FOR=True):
            self.assertEqual(client_ip(request), '203.0.113.7')


class LoginAttemptRateLimitTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = self.create_user('UAP-2025-A1')
        self.other_user = self.create_user('900011')
        self.admin_user = self.create_user('900012')
        self.admin_user.is_staff = True
        self.admin_user.is_superuser = True
        self.admin_user.save(update_fields=['is_staff', 'is_superuser'])

    def test_sixth_attempt_is_blocked_even_with_correct_password(self):
        for _ in range(5):
            self.submit_login('uap-2025-a1', 'wrong-password', '192.0.2.10')

        response = self.submit_login('UAP-2025-A1', 'safe-test-password', '192.0.2.10')

        self.assertContains(response, 'Too many attempts. Try again in 15 minutes.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_same_id_can_log_in_from_another_ip(self):
        for _ in range(5):
            self.submit_login('UAP-2025-A1', 'wrong-password', '192.0.2.10')

        response = self.submit_login('UAP-2025-A1', 'safe-test-password', '192.0.2.11')

        self.assertRedirects(response, '/dashboard/')
        self.assertEqual(self.client.session['_auth_user_id'], str(self.user.pk))

    def test_another_id_can_log_in_from_the_same_ip(self):
        for _ in range(5):
            self.submit_login('UAP-2025-A1', 'wrong-password', '192.0.2.10')

        response = self.submit_login('900011', 'safe-test-password', '192.0.2.10')

        self.assertRedirects(response, '/dashboard/')
        self.assertEqual(self.client.session['_auth_user_id'], str(self.other_user.pk))

    def test_ip_limit_blocks_a_correct_password_after_one_hundred_failures(self):
        key = make_key('login-ip', '192.0.2.10')
        for _ in range(100):
            record(key, 15 * 60)

        response = self.submit_login('UAP-2025-A1', 'safe-test-password', '192.0.2.10')

        self.assertContains(response, 'Too many attempts. Try again in 15 minutes.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_admin_login_uses_the_same_rate_limit(self):
        for _ in range(5):
            self.client.post(reverse('admin:login'), {
                'username': '900012',
                'password': 'wrong-password',
            }, REMOTE_ADDR='192.0.2.12')

        response = self.client.post(reverse('admin:login'), {
            'username': '900012',
            'password': 'safe-test-password',
        }, REMOTE_ADDR='192.0.2.12')

        self.assertContains(response, 'Too many attempts. Try again in 15 minutes.')
        self.assertNotIn('_auth_user_id', self.client.session)

    def submit_login(self, username, password, ip):
        return self.client.post(reverse('login'), {
            'username': username,
            'password': password,
        }, REMOTE_ADDR=ip)

    @staticmethod
    def create_user(uap_id):
        return User.objects.create_user(
            uap_id,
            f'{uap_id}@uap-bd.edu',
            'safe-test-password',
            full_name='Login Test User',
            phone='01712345678',
            email_verified=True,
        )


class DonorFormsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            '123456',
            'donor@uap-bd.edu',
            'safe-test-password',
            full_name='Test Donor',
            phone='01712345678',
            email_verified=True,
        )
        self.donor = DonorProfile.objects.create(
            user=self.user,
            blood_group='A+',
            department='CSE',
            batch_name='2025',
            area='Dhanmondi',
            date_of_birth=date(2000, 1, 1),
            sex='male',
            weight_kg=60,
            district='Dhaka',
            address='Test road',
            health_answered_on=timezone.localdate(),
        )

    def test_registration_fields_and_validation(self):
        form = RegisterForm(data={
            'uap_id': '1234567',
            'full_name': 'New Donor',
            'email': 'new@uap-bd.edu',
            'phone': '01812345678',
            'password1': 'another-safe-password',
            'password2': 'another-safe-password',
        })

        self.assertEqual(
            list(form.fields),
            ['uap_id', 'full_name', 'email', 'phone', 'password1', 'password2'],
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_registration_accepts_any_eight_character_password(self):
        for uap_id, password in (
            ('300010', '12345678'),
            ('300011', 'password'),
            ('1234567', '12345670'),
        ):
            with self.subTest(password=password):
                form = RegisterForm(data={
                    'uap_id': uap_id,
                    'full_name': 'New Donor',
                    'email': f'{uap_id}@uap-bd.edu',
                    'phone': '01812345678',
                    'password1': password,
                    'password2': password,
                })

                self.assertTrue(form.is_valid(), form.errors)

    def test_registration_rejects_seven_character_password(self):
        form = RegisterForm(data={
            'uap_id': '300012',
            'full_name': 'New Donor',
            'email': 'new@uap-bd.edu',
            'phone': '01812345678',
            'password1': '1234567',
            'password2': '1234567',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('password2', form.errors)

    def test_registration_rejects_non_university_email_domains(self):
        for index, email in enumerate((
            'x@gmail.com',
            'x@uap-bd.edu.evil.com',
            'x@sub.uap-bd.edu',
        )):
            with self.subTest(email=email):
                form = RegisterForm(data={
                    'uap_id': f'30002{index}',
                    'full_name': 'New Donor',
                    'email': email,
                    'phone': '01812345678',
                    'password1': 'another-safe-password',
                    'password2': 'another-safe-password',
                })

                self.assertFalse(form.is_valid())
                self.assertEqual(
                    form.errors['email'],
                    ['Use your university email address ending in @uap-bd.edu.'],
                )

    def test_registration_accepts_and_normalizes_university_email(self):
        form = RegisterForm(data={
            'uap_id': '300030',
            'full_name': 'New Donor',
            'email': 'X@UAP-BD.EDU',
            'phone': '01812345678',
            'password1': 'another-safe-password',
            'password2': 'another-safe-password',
        })

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['email'], 'x@uap-bd.edu')
        self.assertEqual(
            form.fields['email'].help_text,
            'Use your university email address ending in @uap-bd.edu.',
        )

    def test_registration_rejects_case_insensitive_duplicate_email(self):
        form = RegisterForm(data={
            'uap_id': '300031',
            'full_name': 'Another Donor',
            'email': 'DONOR@UAP-BD.EDU',
            'phone': '01812345678',
            'password1': 'another-safe-password',
            'password2': 'another-safe-password',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('email', form.errors)

    def test_registration_rejects_case_insensitive_duplicate_uap_id(self):
        User.objects.create_user(
            'UAP-2025-A1',
            'another@uap-bd.edu',
            'safe-test-password',
            full_name='Existing Donor',
            phone='01712345678',
        )
        form = RegisterForm(data={
            'uap_id': 'uap-2025-a1',
            'full_name': 'Another Donor',
            'email': 'new@uap-bd.edu',
            'phone': '01812345678',
            'password1': 'another-safe-password',
            'password2': 'another-safe-password',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('uap_id', form.errors)

    def test_form_inputs_render_keyboard_and_autofill_attributes(self):
        def input_markup(html, field_id):
            return next(
                fragment.split('>', 1)[0]
                for fragment in html.split('<input ')[1:]
                if f'id="{field_id}"' in fragment
            )

        register_html = self.client.get('/register/').content.decode()
        for field_id, attributes in {
            'id_uap_id': ('autocomplete="username"', 'autocapitalize="none"', 'spellcheck="false"'),
            'id_full_name': ('autocomplete="name"',),
            'id_phone': ('type="tel"', 'autocomplete="tel"', 'inputmode="tel"'),
        }.items():
            rendered = input_markup(register_html, field_id)
            for attribute in attributes:
                self.assertIn(attribute, rendered)
        self.assertNotIn('maxlength=', input_markup(register_html, 'id_phone'))

        self.client.force_login(self.user)
        request_html = self.client.get('/requests/new/').content.decode()
        for attribute in ('type="tel"', 'autocomplete="tel"', 'inputmode="tel"'):
            self.assertIn(attribute, input_markup(request_html, 'id_contact_phone'))
        self.assertNotIn('maxlength=', input_markup(request_html, 'id_contact_phone'))
        self.assertIn('inputmode="numeric"', input_markup(request_html, 'id_units'))
        hospital = input_markup(request_html, 'id_hospital')
        self.assertIn('autocapitalize="words"', hospital)
        self.assertIn('placeholder="e.g. Dhaka Medical College Hospital"', hospital)

        dashboard_html = self.client.get('/dashboard/').content.decode()
        self.assertIn('autocapitalize="words"', input_markup(dashboard_html, 'id_location'))

        search_html = self.client.get('/search/').content.decode()
        self.assertIn('enterkeyhint="search"', input_markup(search_html, 'id_q'))

    def test_registration_errors_reference_rendered_descriptions(self):
        response = self.client.post('/register/', data={
            'uap_id': '',
            'full_name': '',
            'email': '',
            'phone': '',
            'password1': '',
            'password2': '',
        })
        html = response.content.decode()
        uap_input = next(
            fragment.split('>', 1)[0]
            for fragment in html.split('<input ')[1:]
            if 'id="id_uap_id"' in fragment
        )
        described_by = re.search(r'aria-describedby="([^"]+)"', uap_input)

        self.assertIsNotNone(described_by, uap_input)
        for error_id in described_by.group(1).split():
            self.assertIn(f'id="{error_id}"', html)
        self.assertContains(response, 'Fix the fields marked below.')

    def test_wrong_login_password_does_not_show_field_error_summary(self):
        response = self.client.post(reverse('login'), {
            'username': self.user.uap_id,
            'password': 'wrong-password',
        })

        self.assertContains(response, 'Please enter a correct')
        self.assertNotContains(response, 'Fix the fields marked below.')

    def test_registration_accepts_string_uap_id(self):
        form = RegisterForm(data={
            'uap_id': 'UAP-2025-A1',
            'full_name': 'New Donor',
            'email': 'new@uap-bd.edu',
            'phone': '01812345678',
            'password1': 'another-safe-password',
            'password2': 'another-safe-password',
        })

        self.assertTrue(form.is_valid(), form.errors)

    def test_registration_rejects_invalid_phone_without_rejecting_string_uap_id(self):
        form = RegisterForm(data={
            'uap_id': 'UAP-2025-A1',
            'full_name': 'New Donor',
            'email': 'new@uap-bd.edu',
            'phone': 'not-a-phone',
            'password1': 'another-safe-password',
            'password2': 'another-safe-password',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('phone', form.errors)
        self.assertNotIn('uap_id', form.errors)

    def test_registration_normalizes_valid_phone_formats_before_saving(self):
        for index, (phone, normalized) in enumerate((
            ('01712-345678', '01712345678'),
            ('+880 1712-345-678', '+8801712345678'),
            ('+14155552671', '+14155552671'),
        )):
            with self.subTest(phone=phone):
                form = RegisterForm(data={
                    'uap_id': f'93000{index}',
                    'full_name': 'New Donor',
                    'email': f'phone-{index}@uap-bd.edu',
                    'phone': phone,
                    'password1': 'another-safe-password',
                    'password2': 'another-safe-password',
                })

                self.assertTrue(form.is_valid(), form.errors)
                user = form.save()
                self.assertEqual(user.phone, normalized)

    def test_registration_rejects_short_or_nonsensical_phone_numbers(self):
        for index, phone in enumerate(('999', '12', '0171234567')):
            with self.subTest(phone=phone):
                form = RegisterForm(data={
                    'uap_id': f'93100{index}',
                    'full_name': 'New Donor',
                    'email': f'invalid-phone-{index}@uap-bd.edu',
                    'phone': phone,
                    'password1': 'another-safe-password',
                    'password2': 'another-safe-password',
                })

                self.assertFalse(form.is_valid())
                self.assertIn('phone', form.errors)

    def test_registration_rejects_duplicate_uap_id(self):
        form = RegisterForm(data={
            'uap_id': self.user.uap_id,
            'full_name': 'Another Donor',
            'email': 'another@uap-bd.edu',
            'phone': '01812345678',
            'password1': 'another-safe-password',
            'password2': 'another-safe-password',
        })

        self.assertFalse(form.is_valid())
        self.assertIn('uap_id', form.errors)

    def test_donor_profile_form_excludes_account_and_status_fields(self):
        form = DonorProfileForm()

        self.assertEqual(
            list(form.fields),
            [
                'blood_group', 'department', 'batch_name', 'area', 'date_of_birth',
                'sex', 'weight_kg', 'district', 'address', 'second_phone',
                'recent_procedure',
                'blood_infection', 'previous_donation', 'consent',
            ],
        )
        self.assertFalse(form.fields['previous_donation'].required)
        self.assertEqual(
            form.fields['previous_donation'].label,
            'Last donation date (leave empty if never)',
        )
        self.assertNotIn('previous_donation', DonorProfileForm(instance=self.donor).fields)
        self.assertFalse(form.fields['second_phone'].required)
        self.assertEqual(form.fields['second_phone'].label, 'Second phone (optional)')
        self.assertEqual(form.fields['weight_kg'].label, 'Body weight (kg)')
        self.assertEqual(form.fields['address'].label, 'Road, house or neighbourhood')
        self.assertEqual(form.fields['date_of_birth'].widget.attrs['autocomplete'], 'bday')
        self.assertEqual(form.fields['weight_kg'].widget.attrs['inputmode'], 'numeric')
        self.assertEqual(form.fields['date_of_birth'].widget.input_type, 'date')
        district_names = [name for name, _ in DonorProfile.DISTRICT_CHOICES]
        self.assertEqual(len(district_names), 64)
        self.assertEqual(district_names, sorted(district_names))
        self.assertEqual(form.fields['second_phone'].widget.input_type, 'tel')
        self.assertEqual(form.fields['second_phone'].widget.attrs['autocomplete'], 'tel')

    def test_donor_profile_form_requires_and_saves_personal_details(self):
        data = self.profile_data()
        data['second_phone'] = '01812-345678'
        form = DonorProfileForm(data=data, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)

        user = User.objects.create_user(
            '123457',
            'new-donor@uap-bd.edu',
            'safe-test-password',
            full_name='New Donor',
            phone='01712345678',
            email_verified=True,
        )
        profile = form.save(commit=False)
        profile.user = user
        profile.save()

        self.assertEqual(profile.date_of_birth, date(2000, 1, 15))
        self.assertEqual(profile.sex, 'female')
        self.assertEqual(profile.weight_kg, 60)
        self.assertEqual(profile.district, 'Dhaka')
        self.assertEqual(profile.address, 'Test road')
        self.assertEqual(profile.second_phone, '01812345678')

    def test_second_phone_is_optional_and_cannot_duplicate_main_phone(self):
        data = self.profile_data()
        form = DonorProfileForm(data=data, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)

        data['second_phone'] = '01712-345678'
        form = DonorProfileForm(data=data, user=self.user)

        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors['second_phone'],
            ['Use a number different from your main phone.'],
        )

    def test_donor_profile_form_requires_every_personal_detail(self):
        for field in ('date_of_birth', 'sex', 'weight_kg', 'district', 'address'):
            with self.subTest(field=field):
                data = self.profile_data()
                del data[field]
                form = DonorProfileForm(data=data)

                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)

    def test_donor_profile_form_rejects_future_birth_and_invalid_weights(self):
        invalid_values = (
            ('date_of_birth', (timezone.localdate() + timedelta(days=1)).isoformat()),
            ('date_of_birth', '1900-01-01'),
            ('weight_kg', '29'),
            ('weight_kg', '201'),
        )
        for field, value in invalid_values:
            with self.subTest(field=field, value=value):
                data = self.profile_data()
                data[field] = value
                form = DonorProfileForm(data=data)

                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)

    def test_donor_profile_form_accepts_age_100_on_the_boundary(self):
        today = timezone.localdate()
        try:
            hundredth_birthday = today.replace(year=today.year - 100)
        except ValueError:
            hundredth_birthday = today.replace(year=today.year - 100, day=28)
        data = self.profile_data()
        data['date_of_birth'] = hundredth_birthday.isoformat()
        form = DonorProfileForm(data=data)

        self.assertTrue(form.is_valid(), form.errors)

    def test_previous_donation_date_rejects_future_and_pre_2000_dates(self):
        base_data = {
            'blood_group': 'O+',
            'department': 'Computer Science and Engineering (CSE)',
            'batch_name': '2026',
            'area': 'Dhanmondi',
            'date_of_birth': '2000-01-15',
            'sex': 'male',
            'weight_kg': 60,
            'district': 'Dhaka',
            'address': 'Test road',
            'recent_procedure': 'no',
            'blood_infection': 'no',
            'consent': 'on',
        }
        invalid_dates = (
            date(1999, 12, 31),
            timezone.localdate() + timedelta(days=1),
        )
        for previous_donation in invalid_dates:
            with self.subTest(previous_donation=previous_donation):
                form = DonorProfileForm(data={
                    **base_data,
                    'previous_donation': previous_donation.isoformat(),
                })

                self.assertFalse(form.is_valid())
                self.assertIn('previous_donation', form.errors)

    @staticmethod
    def profile_data():
        return {
            'blood_group': 'A+',
            'department': 'Computer Science and Engineering (CSE)',
            'batch_name': '2025',
            'area': 'Dhanmondi',
            'date_of_birth': '2000-01-15',
            'sex': 'female',
            'weight_kg': '60',
            'district': 'Dhaka',
            'address': 'Test road',
            'recent_procedure': 'no',
            'blood_infection': 'no',
            'consent': 'on',
        }

    def test_donation_form_rejects_future_date_and_cooldown(self):
        today = timezone.localdate()
        form = DonationForm(
            data={'date': today + timedelta(days=1), 'location': 'UAP'},
            donor=self.donor,
        )

        self.assertFalse(form.is_valid())
        self.assertIn('date', form.errors)

        self.donor.last_donation_date = today - timedelta(days=89)
        form = DonationForm(
            data={'date': today, 'location': 'UAP'},
            donor=self.donor,
        )
        self.assertFalse(form.is_valid())
        self.assertIn('date', form.errors)
        self.assertEqual(form.errors['date'], ['Donation date is within your rest period.'])

    def test_donation_form_accepts_donation_at_eligibility_boundary(self):
        today = timezone.localdate()
        self.donor.last_donation_date = today - timedelta(days=90)
        form = DonationForm(
            data={'date': today, 'location': 'UAP'},
            donor=self.donor,
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_search_form_accepts_supported_filters(self):
        form = SearchForm(data={'blood_group': 'O-', 'area': 'Uttara', 'q': 'CSE'})

        self.assertTrue(form.is_valid(), form.errors)


class EmailVerificationTests(TestCase):
    def test_new_users_start_unverified_and_need_active_accounts_for_contacts(self):
        user = User.objects.create_user(
            'unverified',
            'unverified@example.com',
            'safe-test-password',
            full_name='Unverified User',
            phone='01712345678',
        )

        self.assertFalse(user.email_verified)
        self.assertFalse(user.can_see_contacts)

        user.email_verified = True
        self.assertTrue(user.can_see_contacts)
        user.is_active = False
        self.assertFalse(user.can_see_contacts)

    def test_superusers_are_verified(self):
        user = User.objects.create_superuser(
            'verified-admin',
            'admin@example.com',
            'safe-test-password',
            full_name='Verified Admin',
            phone='01712345678',
        )

        self.assertTrue(user.email_verified)

    @override_settings(DEBUG=True)
    def test_seed_demo_marks_every_demo_user_verified(self):
        call_command('seed_demo')

        self.assertEqual(
            User.objects.filter(uap_id__startswith='201010', email_verified=True).count(),
            11,
        )
        self.assertEqual(
            DonorProfile.objects.get(user__uap_id='20101001').second_phone,
            '01810000001',
        )
        self.assertEqual(
            DonorProfile.objects.get(user__uap_id='20101002').second_phone,
            '',
        )
        profiles = DonorProfile.objects.filter(user__uap_id__startswith='201010')
        self.assertEqual(profiles.count(), 10)
        for profile in profiles:
            self.assertFalse(profile.recent_procedure)
            self.assertFalse(profile.blood_infection)
            self.assertEqual(profile.health_answered_on, timezone.localdate())

    def test_admin_shows_email_verification_in_forms_and_list(self):
        user_admin = admin.site._registry[User]
        fieldset_fields = [
            field
            for _, options in user_admin.fieldsets
            for field in options['fields']
        ]
        add_fieldset_fields = [
            field
            for _, options in user_admin.add_fieldsets
            for field in options['fields']
        ]

        self.assertIn('email_verified', user_admin.list_display)
        self.assertIn('email_verified', fieldset_fields)
        self.assertIn('email_verified', add_fieldset_fields)

    def test_personal_details_are_in_profile_change_form_not_admin_list(self):
        profile_admin = admin.site._registry[DonorProfile]
        private_fields = {
            'date_of_birth', 'sex', 'weight_kg', 'district', 'address',
            'recent_procedure', 'blood_infection', 'health_answered_on',
        }

        self.assertTrue(private_fields.issubset(set(profile_admin.fields)))
        self.assertFalse(private_fields.intersection(profile_admin.list_display))
        self.assertNotIn('consent', {field.name for field in DonorProfile._meta.fields})


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class EmailConfirmationLinkTests(TestCase):
    def test_registration_email_link_confirms_user_and_unlocks_contacts(self):
        response = self.client.post('/register/', {
            'uap_id': '900001',
            'full_name': 'Email Confirm User',
            'email': 'email-confirm@uap-bd.edu',
            'phone': '01712345678',
            'password1': 'safe-test-password',
            'password2': 'safe-test-password',
        })

        self.assertRedirects(response, '/dashboard/')
        user = User.objects.get(uap_id='900001')
        self.assertFalse(user.email_verified)
        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r'https?://testserver(?P<path>/confirm-email/\S+)', mail.outbox[0].body)
        self.assertIsNotNone(link)
        path = link.group('path')

        self.assertContains(self.client.get(path), 'Confirm my email')
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

        response = self.client.post(path)
        self.assertRedirects(response, '/dashboard/')
        user.refresh_from_db()
        self.assertTrue(user.email_verified)

        donor = User.objects.create_user(
            '900002',
            'visible-donor@uap-bd.edu',
            'safe-test-password',
            full_name='Visible Donor',
            phone='01812345678',
            email_verified=True,
        )
        DonorProfile.objects.create(
            user=donor,
            blood_group='O+',
            department='CSE',
            batch_name='2025',
            area='Mirpur',
            date_of_birth=date(2000, 1, 1),
            sex='male',
            weight_kg=60,
            district='Dhaka',
            address='Test road',
            health_answered_on=timezone.localdate(),
        )
        self.assertContains(self.client.get('/search/'), donor.phone)

        self.client.logout()
        response = self.client.get(path)
        self.assertRedirects(response, '/login/', fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_expired_confirmation_link_is_rejected(self):
        user = self.create_user()
        with patch('django.core.signing.time.time', return_value=0):
            token = self.make_token(user)

        response = self.client.get(reverse('confirm_email', kwargs={'token': token}))

        self.assertContains(response, 'This link has expired')
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

    def test_confirmation_link_for_old_email_is_rejected(self):
        user = self.create_user()
        token = self.make_token(user)
        user.email = 'new-address@uap-bd.edu'
        user.save(update_fields=['email'])

        response = self.client.post(reverse('confirm_email', kwargs={'token': token}))

        self.assertContains(response, 'This link has expired')
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

    def test_inactive_account_confirmation_link_is_rejected(self):
        user = self.create_user()
        token = self.make_token(user)
        user.is_active = False
        user.save(update_fields=['is_active'])

        response = self.client.post(reverse('confirm_email', kwargs={'token': token}))

        self.assertContains(response, 'This link has expired')
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

    def test_non_university_account_confirmation_link_is_rejected(self):
        user = self.create_user('outside@example.com')
        token = self.make_token(user)

        response = self.client.post(reverse('confirm_email', kwargs={'token': token}))

        self.assertContains(response, 'This link has expired')
        user.refresh_from_db()
        self.assertFalse(user.email_verified)

    def test_unconfirmed_dashboard_can_resend_and_resend_is_post_only(self):
        user = self.create_user()
        self.client.force_login(user)

        self.assertContains(self.client.get('/dashboard/'), 'Send the link again')
        self.assertEqual(self.client.get(reverse('confirm_email_resend')).status_code, 405)
        response = self.client.post(reverse('confirm_email_resend'))

        self.assertRedirects(response, '/dashboard/')
        self.assertEqual(len(mail.outbox), 1)

    def test_registration_keeps_account_when_confirmation_email_fails(self):
        with patch('donors.emails.send_mail', side_effect=OSError('SMTP unavailable')):
            with self.assertLogs('donors.emails', level='ERROR'):
                response = self.client.post('/register/', {
                    'uap_id': '900003',
                    'full_name': 'Email Fail User',
                    'email': 'email-fail@uap-bd.edu',
                    'phone': '01712345678',
                    'password1': 'safe-test-password',
                    'password2': 'safe-test-password',
                })

        self.assertRedirects(response, '/dashboard/', fetch_redirect_response=False)
        user = User.objects.get(uap_id='900003')
        self.assertFalse(user.email_verified)
        self.assertContains(
            self.client.get('/dashboard/'),
            "We couldn't send the email. Try again from your profile page.",
            html=True,
        )

    @staticmethod
    def create_user(email='email-confirm@uap-bd.edu'):
        return User.objects.create_user(
            '900004',
            email,
            'safe-test-password',
            full_name='Email Confirm User',
            phone='01712345678',
        )

    @staticmethod
    def make_token(user):
        return signing.dumps(
            {'user': user.pk, 'email': user.email},
            salt='confirm-email',
        )


class ConfirmationTests(TestCase):
    def setUp(self):
        self.confirmer = self.create_user('111111', 'confirmer@example.com')
        self.donors = [
            self.create_profile(str(200000 + index), f'donor{index}@example.com')
            for index in range(3)
        ]

    @staticmethod
    def create_user(uap_id, email):
        return User.objects.create_user(
            uap_id,
            email,
            'safe-test-password',
            full_name='Test User',
            phone='01712345678',
            email_verified=True,
        )

    @classmethod
    def create_profile(cls, uap_id, email):
        user = cls.create_user(uap_id, email)
        return DonorProfile.objects.create(
            user=user,
            blood_group='B+',
            department='CSE',
            batch_name='2025',
            area='Mirpur',
            date_of_birth=date(2000, 1, 1),
            sex='male',
            weight_kg=60,
            district='Dhaka',
            address='Test road',
            health_answered_on=timezone.localdate(),
        )

    def test_confirmation_rejects_self_confirmation(self):
        own_profile = DonorProfile.objects.create(
            user=self.confirmer,
            blood_group='B+',
            department='CSE',
            batch_name='2025',
            area='Mirpur',
            date_of_birth=date(2000, 1, 1),
            sex='male',
            weight_kg=60,
            district='Dhaka',
            address='Test road',
            health_answered_on=timezone.localdate(),
        )

        with self.assertRaises(ValidationError):
            create_confirmation(self.confirmer, own_profile)

    def test_confirmation_rejects_duplicate_and_third_daily_confirmation(self):
        today = timezone.localdate()
        create_confirmation(self.confirmer, self.donors[0])
        with self.assertRaises(ValidationError):
            create_confirmation(self.confirmer, self.donors[0])

        create_confirmation(self.confirmer, self.donors[1])
        with self.assertRaises(ValidationError):
            create_confirmation(self.confirmer, self.donors[2])

        self.assertEqual(
            Confirmation.objects.filter(confirmer=self.confirmer, date=today).count(),
            2,
        )

    def test_confirmation_can_be_repeated_on_the_next_day(self):
        first_day = timezone.localdate()
        create_confirmation(self.confirmer, self.donors[0])

        with patch('donors.models.timezone.localdate', return_value=first_day + timedelta(days=1)):
            confirmation = create_confirmation(self.confirmer, self.donors[0])

        self.assertEqual(confirmation.date, first_day + timedelta(days=1))


class PasswordResetTemplateTests(TestCase):
    def test_back_to_login_links_have_the_text_link_class(self):
        paths = (
            reverse('password_reset'),
            reverse('password_reset_done'),
            reverse(
                'password_reset_confirm',
                kwargs={'uidb64': 'invalid', 'token': 'invalid-token'},
            ),
        )

        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)

                self.assertEqual(response.status_code, 200)
                self.assertContains(
                    response,
                    'class="text-link" href="/login/">Back to log in</a>',
                )

    def test_password_reset_rejects_seven_character_password(self):
        user = User.objects.create_user(
            'reset-user',
            'reset@example.com',
            'safe-test-password',
            full_name='Reset User',
            phone='01712345678',
        )
        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
        url = reverse('password_reset_confirm', kwargs={
            'uidb64': uidb64,
            'token': default_token_generator.make_token(user),
        })

        self.client.get(url)
        response = self.client.post(reverse('password_reset_confirm', kwargs={
            'uidb64': uidb64,
            'token': 'set-password',
        }), {
            'new_password1': '1234567',
            'new_password2': '1234567',
        })

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.check_password('1234567'))


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class EmailRateLimitTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = self.create_user('920001', 'reset-limit@example.com')

    def test_password_reset_is_limited_to_three_per_email_across_both_urls(self):
        paths = (
            '/password-reset/',
            '/password_reset/',
            '/password-reset/',
            '/password_reset/',
        )
        for index, path in enumerate(paths):
            email = self.user.email.upper() if index == 2 else self.user.email
            response = self.client.post(
                path,
                {'email': email},
                REMOTE_ADDR='192.0.2.20',
            )

            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.url, reverse('password_reset_done'))

        self.assertEqual(len(mail.outbox), 3)

    def test_password_reset_is_limited_to_ten_per_ip(self):
        for index in range(11):
            user = self.create_user(
                f'9201{index:02d}',
                f'reset-ip-{index}@example.com',
            )
            response = self.client.post(
                '/password_reset/',
                {'email': user.email},
                REMOTE_ADDR='192.0.2.21',
            )

            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.url, reverse('password_reset_done'))

        self.assertEqual(len(mail.outbox), 10)

    def test_password_reset_over_limit_keeps_redirect_and_sends_nothing(self):
        key = make_key('password-reset-email', self.user.email.lower())
        for _ in range(3):
            record(key, 60 * 60)

        response = self.client.post(
            '/password_reset/',
            {'email': self.user.email},
            REMOTE_ADDR='192.0.2.22',
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('password_reset_done'))
        self.assertEqual(len(mail.outbox), 0)

    def test_confirmation_resend_is_limited_to_three_per_account(self):
        user = self.create_user('920002', 'resend-limit@uap-bd.edu', email_verified=False)
        self.client.force_login(user)

        for _ in range(3):
            response = self.client.post(reverse('confirm_email_resend'))
            self.assertRedirects(response, '/dashboard/')

        self.assertEqual(len(mail.outbox), 3)
        response = self.client.post(reverse('confirm_email_resend'))

        self.assertRedirects(response, '/dashboard/', fetch_redirect_response=False)
        self.assertContains(
            self.client.get('/dashboard/'),
            'You asked for a link recently. Try again in an hour.',
        )
        self.assertEqual(len(mail.outbox), 3)

    @staticmethod
    def create_user(uap_id, email, email_verified=True):
        return User.objects.create_user(
            uap_id,
            email,
            'safe-test-password',
            full_name='Rate Limit User',
            phone='01712345678',
            email_verified=email_verified,
        )


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AccountManagementTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            '940001',
            'account-owner@uap-bd.edu',
            'safe-test-password',
            full_name='Account Owner',
            phone='01712345678',
            email_verified=True,
        )
        self.profile = make_profile(self.user)

    def test_account_edit_updates_phone_and_shows_the_uap_id_without_editing_it(self):
        self.client.force_login(self.user)
        response = self.client.get('/account/')

        self.assertContains(response, self.user.uap_id)
        self.assertNotContains(response, 'name="uap_id"')
        self.assertContains(self.client.get('/dashboard/'), 'Edit account')
        self.assertContains(self.client.get('/dashboard/'), 'Change password')

        response = self.client.post('/account/', {
            'full_name': self.user.full_name,
            'phone': '01812-345678',
            'email': self.user.email,
        })

        self.assertRedirects(response, '/account/')
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone, '01812345678')
        self.assertTrue(self.user.email_verified)
        self.assertContains(self.client.get('/search/'), self.user.phone)
        self.assertEqual(len(mail.outbox), 0)

    def test_email_change_unverifies_and_counts_toward_the_resend_limit(self):
        resend_key = make_key('confirm-email-resend', self.user.pk)
        record(resend_key, 60 * 60)
        record(resend_key, 60 * 60)
        self.client.force_login(self.user)

        response = self.client.post('/account/', {
            'full_name': self.user.full_name,
            'phone': self.user.phone,
            'email': 'new-account@uap-bd.edu',
        })

        self.assertRedirects(response, '/account/')
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'new-account@uap-bd.edu')
        self.assertFalse(self.user.email_verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['new-account@uap-bd.edu'])
        self.assertNotContains(self.client.get('/search/'), self.user.phone)

        response = self.client.post(reverse('confirm_email_resend'))
        self.assertRedirects(response, '/dashboard/', fetch_redirect_response=False)
        self.assertContains(
            self.client.get('/dashboard/'),
            'You asked for a link recently. Try again in an hour.',
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_account_email_uses_university_and_duplicate_rules(self):
        other = User.objects.create_user(
            '940003',
            'other-account@uap-bd.edu',
            'safe-test-password',
            full_name='Other Account',
            phone='01712345678',
            email_verified=True,
        )
        for email in (other.email, 'new-address@example.com'):
            with self.subTest(email=email):
                form = AccountForm(
                    data={
                        'full_name': self.user.full_name,
                        'phone': self.user.phone,
                        'email': email,
                    },
                    instance=self.user,
                )

                self.assertFalse(form.is_valid())
                self.assertIn('email', form.errors)

    def test_password_change_pages_use_the_site_header_but_admin_does_not(self):
        self.client.force_login(self.user)

        self.assertContains(self.client.get('/password_change/'), 'class="site-header"')
        response = self.client.post('/password_change/', {
            'old_password': 'safe-test-password',
            'new_password1': 'another-safe-password',
            'new_password2': 'another-safe-password',
        })
        self.assertRedirects(response, '/password_change/done/')
        self.assertContains(self.client.get('/password_change/done/'), 'class="site-header"')

        admin_user = User.objects.create_superuser(
            '940002',
            'admin-owner@uap-bd.edu',
            'safe-test-password',
            full_name='Admin Owner',
            phone='01712345678',
        )
        self.client.force_login(admin_user)
        self.assertNotContains(self.client.get('/admin/password_change/'), 'class="site-header"')


class DonorViewsTests(TestCase):
    def setUp(self):
        self.owner = self.create_user('300001', 'owner@example.com', 'Alice Donor')
        self.owner_profile = self.create_profile(
            self.owner,
            blood_group='A+',
            department='Computer Science',
            area='Dhanmondi',
        )
        self.other = self.create_user('300002', 'other@example.com', 'Bob Donor')
        self.other_profile = self.create_profile(
            self.other,
            blood_group='B+',
            department='Engineering',
            area='Uttara',
        )
        self.hidden = self.create_user('300003', 'hidden@example.com', 'Hidden Donor')
        self.hidden_profile = self.create_profile(
            self.hidden,
            blood_group='O+',
            department='Medicine',
            area='Mirpur',
            is_hidden=True,
        )

    @staticmethod
    def create_user(uap_id, email, full_name):
        return User.objects.create_user(
            uap_id,
            email,
            'safe-test-password',
            full_name=full_name,
            phone='01712345678',
            email_verified=True,
        )

    @staticmethod
    def create_profile(user, blood_group='A+', department='CSE', area='Dhanmondi', **extra_fields):
        profile_fields = {
            'blood_group': blood_group,
            'department': department,
            'batch_name': '2025',
            'area': area,
            'date_of_birth': date(2000, 1, 1),
            'sex': 'male',
            'weight_kg': 60,
            'district': 'Dhaka',
            'address': 'Test road',
            'recent_procedure': False,
            'blood_infection': False,
            'health_answered_on': timezone.localdate(),
        }
        profile_fields.update(extra_fields)
        return DonorProfile.objects.create(user=user, **profile_fields)

    def test_home_displays_site_statistics(self):
        Donation.objects.create(donor=self.owner_profile)

        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_donations'], 1)
        self.assertEqual(response.context['active_users'], 3)
        self.assertEqual(response.context['visible_donors'], 2)

    def test_inactive_accounts_are_excluded_from_public_pages(self):
        suspended = self.create_user('300006', 'suspended@example.com', 'Suspended Donor')
        suspended_profile = self.create_profile(
            suspended,
            blood_group='O+',
            department='Medicine',
        )
        make_request(suspended, blood_group='O+')
        Donation.objects.create(donor=self.owner_profile)
        Donation.objects.create(donor=suspended_profile)
        suspended.is_active = False
        suspended.save(update_fields=['is_active'])

        home_response = self.client.get('/')
        self.assertEqual(home_response.context['visible_donors'], 2)
        self.assertEqual(dict(home_response.context['blood_groups'])['O+'], 0)
        self.assertEqual(home_response.context['total_donations'], 1)
        self.assertNotContains(home_response, suspended.full_name)

        for path in ('/search/', '/requests/'):
            with self.subTest(path=path):
                self.assertNotContains(self.client.get(path), suspended.full_name)

        self.client.force_login(self.owner)
        response = self.client.post(reverse('confirm', args=[suspended_profile.pk]))
        self.assertEqual(response.status_code, 404)

    def test_unconfirmed_accounts_cannot_see_contacts_or_appear_in_public_lists(self):
        self.owner.email_verified = False
        self.owner.save(update_fields=['email_verified'])
        self.other_profile.batch_name = 'OtherBatch'
        self.other_profile.save(update_fields=['batch_name'])
        blood_request = make_request(self.other)

        for user in (None, self.owner):
            if user is None:
                self.client.logout()
            else:
                self.client.force_login(user)

            search_response = self.client.get('/search/')
            self.assertContains(search_response, self.other.full_name)
            self.assertContains(search_response, self.other_profile.department)
            self.assertNotContains(search_response, self.other_profile.batch_name)
            self.assertNotContains(search_response, self.other.phone)
            self.assertNotContains(search_response, self.owner.full_name)

            for path in ('/', '/requests/'):
                with self.subTest(user=user, path=path):
                    response = self.client.get(path)
                    self.assertNotContains(response, blood_request.contact_phone)
                    self.assertNotContains(response, self.other.full_name)

        home_response = self.client.get('/')
        self.assertEqual(home_response.context['active_users'], 2)

    def test_personal_details_are_only_shown_on_their_owners_dashboard(self):
        self.owner_profile.date_of_birth = date(1980, 1, 1)
        self.owner_profile.address = 'Private Test Road 9'
        self.owner_profile.save(update_fields=['date_of_birth', 'address'])
        self.client.force_login(self.other)

        for path in ('/dashboard/', '/search/', '/requests/'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertNotContains(response, '1980-01-01')
                self.assertNotContains(response, 'Private Test Road 9')

        self.client.force_login(self.owner)
        response = self.client.get('/dashboard/')
        self.assertContains(response, '1980-01-01')
        self.assertContains(response, 'Private Test Road 9')

    def test_unconfirmed_accounts_cannot_confirm_or_post_requests(self):
        self.owner.email_verified = False
        self.owner.save(update_fields=['email_verified'])
        self.client.force_login(self.owner)

        response = self.client.post(reverse('confirm', args=[self.other_profile.pk]))
        self.assertRedirects(response, '/dashboard/', fetch_redirect_response=False)
        self.assertFalse(
            Confirmation.objects.filter(confirmer=self.owner, donor=self.other_profile).exists()
        )
        self.assertContains(self.client.get('/dashboard/'), 'Confirm your email first.')

        response = self.client.post('/requests/new/', {
            'blood_group': 'O+',
            'units': 1,
            'hospital': 'DMCH',
            'area': 'Uttara',
            'needed_by': timezone.localdate().isoformat(),
            'contact_phone': '01712345678',
            'note': '',
        })
        self.assertRedirects(response, '/dashboard/', fetch_redirect_response=False)
        self.assertFalse(BloodRequest.objects.filter(requester=self.owner).exists())
        dashboard_response = self.client.get('/dashboard/')
        self.assertContains(dashboard_response, 'Confirm your email first.')
        self.assertContains(
            dashboard_response,
            'Confirm your email to appear in search and see phone numbers.',
        )

    def test_mobile_navigation_marks_current_page_and_names_menu_summary(self):
        response = self.client.get('/search/')
        content = response.content.decode()
        desktop_nav = content.split(
            '<nav class="desktop-nav" aria-label="Main navigation">', 1
        )[1].split('</nav>', 1)[0]
        mobile_nav = content.split(
            '<nav aria-label="Mobile navigation">', 1
        )[1].split('</nav>', 1)[0]

        self.assertIn('href="/search/" aria-current="page">Find donors</a>', mobile_nav)
        self.assertIn('href="/help/">How to use</a>', desktop_nav)
        self.assertIn('href="/help/">How to use</a>', mobile_nav)
        self.assertNotIn('<summary aria-label="Open menu"', content)

        help_response = self.client.get('/help/')
        help_nav = help_response.content.decode().split(
            '<nav aria-label="Mobile navigation">', 1
        )[1].split('</nav>', 1)[0]
        self.assertIn('href="/help/" aria-current="page">How to use</a>', help_nav)

    def test_unfiltered_search_keeps_filters_first(self):
        response = self.client.get('/search/')

        self.assertContains(response, '<div class="search-layout">')
        self.assertNotContains(response, 'Change filters')

    def test_search_page_links_mobile_results_to_filters(self):
        response = self.client.get('/search/?blood_group=B%2B')
        content = response.content.decode()
        results_head = content.split('<div class="results-head">', 1)[1].split('</div>', 1)[0]

        self.assertIn('id="filters"', content)
        self.assertIn(
            '<a class="text-link only-mobile" href="#filters">Change filters</a>',
            results_head,
        )

    def test_search_filters_hidden_donors_and_matches_case_insensitively(self):
        response = self.client.get('/search/', {
            'blood_group': 'A+',
            'q': 'computer',
        })

        self.assertEqual(response.status_code, 200)
        results = list(response.context['page_obj'].object_list)
        self.assertEqual([profile.pk for profile in results], [self.owner_profile.pk])
        self.assertNotContains(response, self.hidden.full_name)

    def test_search_filters_by_blood_group(self):
        response = self.client.get('/search/', {'blood_group': 'A+'})

        self.assertEqual(
            [profile.pk for profile in response.context['page_obj'].object_list],
            [self.owner_profile.pk],
        )

    def test_search_query_matches_name_department_and_area(self):
        for query in ('Alice', 'science', 'dhanmondi'):
            with self.subTest(query=query):
                response = self.client.get('/search/', {'q': query})

                self.assertEqual(
                    [profile.pk for profile in response.context['page_obj'].object_list],
                    [self.owner_profile.pk],
                )

    def test_search_does_not_match_uap_id_for_visitors_or_members(self):
        for user in (None, self.other):
            if user is not None:
                self.client.force_login(user)

            with self.subTest(user=user):
                response = self.client.get('/search/', {'q': '300001'})

                self.assertEqual(list(response.context['page_obj'].object_list), [])

    def test_search_orders_eligible_donors_first_and_oldest_date_first(self):
        today = timezone.localdate()
        self.owner_profile.last_donation_date = today - timedelta(days=95)
        self.owner_profile.save(update_fields=['last_donation_date'])
        self.other_profile.last_donation_date = today - timedelta(days=89)
        self.other_profile.save(update_fields=['last_donation_date'])
        third = self.create_user('300004', 'third@example.com', 'Third Donor')
        third_profile = self.create_profile(third, last_donation_date=today - timedelta(days=91))

        response = self.client.get('/search/')

        self.assertEqual(
            list(response.context['page_obj'].object_list),
            [self.owner_profile, third_profile, self.other_profile],
        )

    def test_search_uses_primary_key_to_order_ties_across_pages(self):
        profiles = []
        for index in range(25):
            user = self.create_user(
                f'322{index:03d}',
                f'pagination-{index}@example.com',
                f'Pagination Donor {index}',
            )
            profiles.append(
                self.create_profile(
                    user,
                    department='Pagination Group',
                )
            )

        first_page = self.client.get('/search/', {'q': 'Pagination Group', 'page': 1})
        second_page = self.client.get('/search/', {'q': 'Pagination Group', 'page': 2})
        first_ids = [profile.pk for profile in first_page.context['page_obj'].object_list]
        second_ids = [profile.pk for profile in second_page.context['page_obj'].object_list]

        order_by = first_page.context['page_obj'].paginator.object_list.query.order_by
        self.assertEqual(order_by[-1], 'pk')
        self.assertEqual(first_ids + second_ids, sorted(profile.pk for profile in profiles))
        self.assertTrue(set(first_ids).isdisjoint(second_ids))

    def test_phone_numbers_are_only_rendered_for_authenticated_users(self):
        anonymous_response = self.client.get('/search/')
        self.assertNotContains(anonymous_response, self.owner.phone)

        self.client.force_login(self.other)
        authenticated_response = self.client.get('/search/')
        self.assertContains(authenticated_response, self.owner.phone)

    def test_second_phone_is_only_rendered_for_confirmed_members(self):
        self.owner_profile.second_phone = '01810000001'
        self.owner_profile.save(update_fields=['second_phone'])

        self.assertNotContains(self.client.get('/search/'), self.owner_profile.second_phone)

        self.client.force_login(self.other)
        self.assertContains(self.client.get('/search/'), self.owner_profile.second_phone)

        self.other.email_verified = False
        self.other.save(update_fields=['email_verified'])
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get('/search/'), self.owner_profile.second_phone)

    def test_confirmation_requires_login_and_post(self):
        url = f'/donors/{self.other_profile.pk}/confirm/'
        response = self.client.post(url)
        self.assertRedirects(response, f'/login/?next={url}')

        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 405)
        response = self.client.post(url)
        self.assertRedirects(response, '/search/')
        self.assertTrue(
            Confirmation.objects.filter(confirmer=self.owner, donor=self.other_profile).exists()
        )

    def test_confirmation_preserves_the_filtered_search_page(self):
        for index in range(20):
            user = self.create_user(
                f'3210{index:02d}',
                f'page-two-{index}@example.com',
                f'Page Two Donor {index}',
            )
            self.create_profile(user, blood_group='B+')
        self.client.force_login(self.owner)
        search_url = '/search/?blood_group=B%2B&page=2'
        response = self.client.get(search_url)
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertContains(response, 'Confirm they agreed')
        self.assertContains(
            response,
            'value="/search/?blood_group=B%2B&amp;page=2"',
        )

        donor = response.context['page_obj'].object_list[0]
        response = self.client.post(
            reverse('confirm', args=[donor.pk]),
            {'next': search_url},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, search_url)

    def test_confirmation_ignores_external_next_and_help_uses_new_button_name(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse('confirm', args=[self.other_profile.pk]),
            {'next': 'https://outside.example/steal'},
        )

        self.assertRedirects(response, '/search/', fetch_redirect_response=False)
        self.assertContains(self.client.get('/help/'), 'Confirm they agreed')

    def test_registration_creates_user_and_logs_them_in(self):
        response = self.client.post('/register/', {
            'uap_id': '300005',
            'full_name': 'New Donor',
            'email': 'new@uap-bd.edu',
            'phone': '01812345678',
            'password1': 'brand-new-safe-passphrase-482!',
            'password2': 'brand-new-safe-passphrase-482!',
        })

        self.assertRedirects(response, '/dashboard/')
        self.assertTrue(self.client.session.get('_auth_user_id'))
        self.assertTrue(User.objects.filter(uap_id='300005').exists())

    def test_builtin_auth_pages_render_and_logout_is_post_only(self):
        login_response = self.client.get('/login/')
        reset_response = self.client.get('/password-reset/')

        self.assertEqual(login_response.status_code, 200)
        self.assertContains(login_response, 'UAP ID')
        self.assertEqual(reset_response.status_code, 200)

        self.client.force_login(self.owner)
        self.assertEqual(self.client.get('/logout/').status_code, 405)
        self.assertRedirects(self.client.post('/logout/'), '/')

    def test_dashboard_requires_login_and_updates_profile_and_donation(self):
        response = self.client.get('/dashboard/')
        self.assertRedirects(response, '/login/?next=/dashboard/')

        self.client.force_login(self.owner)
        response = self.client.post('/dashboard/', {
            'action': 'save_profile',
            'blood_group': 'AB+',
            'department': 'Computer Science and Engineering (CSE)',
            'batch_name': '2026',
            'area': 'Gulshan',
            'date_of_birth': '2000-01-15',
            'sex': 'male',
            'weight_kg': 60,
            'district': 'Dhaka',
            'address': 'Test road',
            'recent_procedure': 'no',
            'blood_infection': 'no',
            'consent': 'on',
        })
        self.assertRedirects(response, '/dashboard/')
        self.owner_profile.refresh_from_db()
        self.assertEqual(self.owner_profile.blood_group, 'AB+')
        self.assertEqual(self.owner_profile.health_answered_on, timezone.localdate())

        today = timezone.localdate()
        response = self.client.post('/dashboard/', {
            'action': 'record_donation',
            'date': today.isoformat(),
            'location': 'UAP Blood Bank Center',
        })
        self.assertRedirects(response, '/dashboard/')
        self.owner_profile.refresh_from_db()
        self.assertEqual(self.owner_profile.last_donation_date, today)
        self.assertTrue(Donation.objects.filter(donor=self.owner_profile, date=today).exists())

    def test_new_donor_reports_a_recent_donation_and_is_shown_resting(self):
        new_user = self.create_user('300010', 'new-donor@example.com', 'New Donor')
        self.client.force_login(new_user)
        today = timezone.localdate()
        previous_donation = today - timedelta(days=10)
        response = self.client.get('/dashboard/')
        self.assertContains(response, 'Last donation date (leave empty if never)')

        response = self.client.post('/dashboard/', {
            'action': 'save_profile',
            'blood_group': 'O+',
            'department': 'Pharmacy',
            'batch_name': '2026',
            'area': 'Dhanmondi',
            'date_of_birth': '2000-01-15',
            'sex': 'male',
            'weight_kg': 60,
            'district': 'Dhaka',
            'address': 'Test road',
            'recent_procedure': 'no',
            'blood_infection': 'no',
            'consent': 'on',
            'previous_donation': previous_donation.isoformat(),
        })

        self.assertRedirects(response, '/dashboard/')
        donor = DonorProfile.objects.get(user=new_user)
        donation = Donation.objects.get(donor=donor)
        self.assertEqual(donation.date, previous_donation)
        self.assertEqual(donation.location, 'Reported when joining')
        donor.refresh_from_db()
        self.assertEqual(donor.last_donation_date, previous_donation)
        response = self.client.get('/dashboard/')
        self.assertContains(response, '80 days until you can donate again')
        self.assertNotContains(response, 'You can donate now')

    def test_dashboard_can_remove_an_own_donation_and_recalculate_the_latest_date(self):
        earlier = Donation.objects.create(
            donor=self.owner_profile,
            date=timezone.localdate() - timedelta(days=180),
        )
        later = Donation.objects.create(
            donor=self.owner_profile,
            date=timezone.localdate() - timedelta(days=100),
        )
        self.client.force_login(self.owner)

        response = self.client.post('/dashboard/', {
            'action': 'remove_donation',
            'donation_id': later.pk,
        })

        self.assertRedirects(response, '/dashboard/')
        self.assertFalse(Donation.objects.filter(pk=later.pk).exists())
        self.owner_profile.refresh_from_db()
        self.assertEqual(self.owner_profile.last_donation_date, earlier.date)

    def test_dashboard_cannot_remove_another_users_donation(self):
        donation = Donation.objects.create(donor=self.other_profile)
        self.client.force_login(self.owner)

        response = self.client.post('/dashboard/', {
            'action': 'remove_donation',
            'donation_id': donation.pk,
        })

        self.assertEqual(response.status_code, 404)
        self.assertTrue(Donation.objects.filter(pk=donation.pk).exists())

    def test_dashboard_can_toggle_donor_visibility(self):
        self.client.force_login(self.owner)

        response = self.client.post('/dashboard/', {'action': 'toggle_visibility'})

        self.assertRedirects(response, '/dashboard/')
        self.owner_profile.refresh_from_db()
        self.assertTrue(self.owner_profile.is_hidden)

    def test_delete_account_requires_post_and_cascades(self):
        Donation.objects.create(donor=self.owner_profile)
        Confirmation.objects.create(confirmer=self.owner, donor=self.other_profile)
        Confirmation.objects.create(confirmer=self.other, donor=self.owner_profile)
        url = '/account/delete/'
        self.client.force_login(self.owner)

        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertFalse(User.objects.filter(pk=self.owner.pk).exists())
        self.assertFalse(DonorProfile.objects.filter(pk=self.owner_profile.pk).exists())
        self.assertFalse(Donation.objects.filter(donor_id=self.owner_profile.pk).exists())
        self.assertFalse(Confirmation.objects.filter(confirmer_id=self.owner.pk).exists())
        self.assertFalse(Confirmation.objects.filter(donor_id=self.owner_profile.pk).exists())


from donors.forms import BloodRequestForm  # noqa: E402
from donors.models import BloodRequest, COMPATIBLE_DONORS, can_donate_to  # noqa: E402
from donors.templatetags.blood import spoken  # noqa: E402


def make_user(uap_id, phone='01712345678'):
    return User.objects.create_user(
        uap_id, f'{uap_id}@example.com', 'safe-test-password',
        full_name=f'User {uap_id}', phone=phone, email_verified=True,
    )


def make_profile(user, blood_group='A+', **extra):
    profile_fields = {
        'blood_group': blood_group,
        'department': 'Computer Science and Engineering (CSE)',
        'batch_name': '2025',
        'area': 'Dhanmondi',
        'date_of_birth': date(2000, 1, 1),
        'sex': 'male',
        'weight_kg': 60,
        'district': 'Dhaka',
        'address': 'Test road',
        'recent_procedure': False,
        'blood_infection': False,
        'health_answered_on': timezone.localdate(),
    }
    profile_fields.update(extra)
    return DonorProfile.objects.create(user=user, **profile_fields)


def make_request(user, blood_group='A+', days=1, **extra):
    return BloodRequest.objects.create(
        requester=user, blood_group=blood_group, hospital='DMCH', area='Dhanmondi',
        needed_by=timezone.localdate() + timedelta(days=days),
        contact_phone='01712345678', **extra,
    )


class RestMeterAccessibilityTests(TestCase):
    def setUp(self):
        today = timezone.localdate()
        self.cooldown_user = make_user('20101003')
        self.cooldown_profile = make_profile(
            self.cooldown_user,
            'B+',
            last_donation_date=today - timedelta(days=30),
        )
        self.eligible_user = make_user('20101001')
        make_profile(
            self.eligible_user,
            'A+',
            last_donation_date=today - timedelta(days=90),
        )

    def test_cooldown_meter_explains_days_until_donating(self):
        self.client.force_login(self.cooldown_user)

        response = self.client.get('/dashboard/')

        self.assertContains(
            response,
            f'aria-valuetext="{self.cooldown_profile.days_until_eligible} days until your rest period ends"',
        )

    def test_one_day_cooldown_uses_singular_meter_text(self):
        self.cooldown_profile.last_donation_date = timezone.localdate() - timedelta(days=89)
        self.cooldown_profile.save(update_fields=['last_donation_date'])
        self.client.force_login(self.cooldown_user)

        response = self.client.get('/dashboard/')

        self.assertContains(response, 'aria-valuetext="1 day until your rest period ends"')

    def test_eligible_meter_says_ready_to_donate(self):
        self.client.force_login(self.eligible_user)

        response = self.client.get('/dashboard/')

        self.assertContains(response, 'aria-valuetext="Rest period complete"')

    def test_whatsapp_link_announces_new_tab(self):
        self.client.force_login(self.eligible_user)

        response = self.client.get('/search/')

        self.assertContains(
            response,
            'rel="noopener">WhatsApp<span class="visually-hidden"> (opens WhatsApp)</span></a>',
        )


class SpokenBloodGroupTests(TestCase):
    def test_all_blood_groups_have_spoken_names(self):
        for code, spoken_name in (
            ('A+', 'A positive'), ('A-', 'A negative'),
            ('B+', 'B positive'), ('B-', 'B negative'),
            ('AB+', 'AB positive'), ('AB-', 'AB negative'),
            ('O+', 'O positive'), ('O-', 'O negative'),
        ):
            with self.subTest(code=code):
                self.assertEqual(spoken(code), spoken_name)

        self.assertEqual(spoken('unknown'), 'unknown')

    def test_dashboard_blood_group_uses_spoken_accessible_name(self):
        user = make_user('spoken-dashboard')
        make_profile(user, 'B+')
        self.client.force_login(user)

        response = self.client.get('/dashboard/')

        self.assertContains(
            response,
            '<span class="blood-type blood-type-lg" role="img" aria-label="Blood group B positive">B+</span>',
        )
        self.assertContains(
            response,
            'people looking for <span aria-hidden="true">B+</span><span class="visually-hidden">B positive</span> can call you.',
        )


class CompatibilityTests(TestCase):
    def test_can_donate_to(self):
        self.assertEqual(set(can_donate_to('O-')), set(COMPATIBLE_DONORS))
        self.assertEqual(len(can_donate_to('O-')), 8)
        self.assertEqual(can_donate_to('AB+'), ['AB+'])


class UserAndProfileTests(TestCase):
    def test_whatsapp_number(self):
        self.assertEqual(make_user('wa1', '01712345678').whatsapp_number, '8801712345678')
        self.assertEqual(make_user('wa2', '+8801712345678').whatsapp_number, '8801712345678')

    def test_cooldown_properties(self):
        profile = make_profile(make_user('cd1'))
        self.assertEqual((profile.days_until_eligible, profile.cooldown_percent), (0, 100))
        profile.last_donation_date = timezone.localdate() - timedelta(days=30)
        self.assertEqual((profile.days_until_eligible, profile.cooldown_percent), (60, 33))


class DonorEligibilityTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()

    def test_age_boundaries_are_inclusive_at_18_and_60(self):
        eighteenth_birthday = self.years_ago(18)
        sixty_first_birthday = self.years_ago(61)
        profiles = []
        for index, (age, date_of_birth, expected_fit) in enumerate((
            ('17', eighteenth_birthday + timedelta(days=1), False),
            ('18', eighteenth_birthday, True),
            ('60', sixty_first_birthday + timedelta(days=1), True),
            ('61', sixty_first_birthday, False),
        )):
            profile = make_profile(
                make_user(f'eligibility-age-{index}'),
                date_of_birth=date_of_birth,
                sex='male',
                weight_kg=60,
            )
            profiles.append((profile, expected_fit))

        for profile, expected_fit in profiles:
            with self.subTest(date_of_birth=profile.date_of_birth):
                self.assertEqual(profile.is_fit, expected_fit)

        fit_ids = set(DonorProfile.objects.fit().values_list('pk', flat=True))
        self.assertEqual(
            fit_ids,
            {profile.pk for profile, expected_fit in profiles if expected_fit},
        )

    def test_weights_49_and_50_set_fit_boundary(self):
        profiles = []
        for index, (weight, expected_fit) in enumerate(((49, False), (50, True))):
            profile = make_profile(
                make_user(f'eligibility-weight-{index}'),
                date_of_birth=self.years_ago(30),
                sex='male',
                weight_kg=weight,
            )
            profiles.append((profile, expected_fit))

        for profile, expected_fit in profiles:
            self.assertEqual(profile.is_fit, expected_fit)
        self.assertIn('Your weight must be at least 50 kg.', profiles[0][0].profile_problems())

    def test_rested_but_unfit_donor_can_record_a_donation(self):
        profile = make_profile(
            make_user('eligibility-unfit-rested'),
            date_of_birth=self.years_ago(30),
            sex='male',
            weight_kg=49,
        )
        form = DonationForm(
            data={'date': self.today.isoformat(), 'location': 'UAP'},
            donor=profile,
        )

        self.assertTrue(profile.is_rested)
        self.assertFalse(profile.is_fit)
        self.assertTrue(form.is_valid(), form.errors)

    def test_rest_boundaries_are_90_days_for_men_and_120_for_women(self):
        cases = (
            ('male', 89, False, 1),
            ('male', 90, True, 0),
            ('female', 119, False, 1),
            ('female', 120, True, 0),
        )
        profiles = []
        for index, (sex, days_since, rested, days_left) in enumerate(cases):
            profile = make_profile(
                make_user(f'eligibility-rest-{index}'),
                date_of_birth=self.years_ago(30),
                sex=sex,
                weight_kg=60,
                last_donation_date=self.today - timedelta(days=days_since),
            )
            profiles.append((profile, rested))

            with self.subTest(sex=sex, days_since=days_since):
                self.assertEqual(profile.rest_days, 120 if sex == 'female' else 90)
                self.assertEqual(profile.is_rested, rested)
                self.assertEqual(profile.days_until_eligible, days_left)
                self.assertEqual(
                    DonorProfile.objects.rested().filter(pk=profile.pk).exists(),
                    rested,
                )

        response = self.client.get('/search/')
        eligible_by_id = {
            profile.pk: profile.eligible_for_search
            for profile in response.context['page_obj'].object_list
        }
        for profile, rested in profiles:
            self.assertEqual(eligible_by_id[profile.pk], rested)

    def test_home_counts_only_fit_donors_who_are_rested(self):
        make_profile(
            make_user('eligibility-home-fit'),
            'A+',
            date_of_birth=self.years_ago(30),
            sex='female',
            weight_kg=60,
            last_donation_date=self.today - timedelta(days=120),
        )
        make_profile(
            make_user('eligibility-home-unfit'),
            'A+',
            date_of_birth=self.years_ago(30),
            sex='male',
            weight_kg=49,
        )

        response = self.client.get('/')

        self.assertEqual(dict(response.context['blood_groups'])['A+'], 1)
        self.assertEqual(response.context['visible_donors'], 1)

    def test_unfit_donor_is_not_searchable_and_only_sees_the_reason(self):
        user = make_user('eligibility-unfit')
        profile = make_profile(
            user,
            date_of_birth=self.years_ago(30),
            sex='male',
            weight_kg=49,
        )

        response = self.client.get('/search/', {'q': user.full_name})
        self.assertEqual(list(response.context['page_obj'].object_list), [])

        other = make_user('eligibility-other')
        self.client.force_login(other)
        self.assertNotContains(self.client.get('/dashboard/'), 'Your weight must be at least 50 kg.')

        self.client.force_login(user)
        response = self.client.get('/dashboard/')
        self.assertContains(response, 'You are not listed')
        self.assertContains(response, 'Your weight must be at least 50 kg.')
        self.assertNotContains(response, 'You can donate now')
        self.assertContains(response, 'Record a donation')
        self.assertEqual(response.context['matching_requests'], [])
        self.assertTrue(profile.is_rested)
        self.assertFalse(profile.is_eligible)

    def test_incomplete_details_have_a_profile_problem(self):
        profile = make_profile(
            make_user('eligibility-incomplete'),
            date_of_birth=None,
            sex='',
            weight_kg=None,
            district='',
            address='',
        )

        self.assertEqual(profile.profile_problems(), ['Complete your donor details.'])
        self.assertFalse(profile.is_fit)
        self.assertFalse(DonorProfile.objects.fit().filter(pk=profile.pk).exists())

    def years_ago(self, years):
        try:
            return self.today.replace(year=self.today.year - years)
        except ValueError:
            return self.today.replace(year=self.today.year - years, day=28)


class HealthQuestionTests(TestCase):
    def setUp(self):
        self.user = make_user('health-profile')
        self.profile = make_profile(self.user, sex='female', recent_procedure=True)

    def test_questions_have_no_defaults_and_saved_answers_prefill(self):
        new_form = DonorProfileForm()
        for field in ('recent_procedure', 'blood_infection'):
            self.assertFalse(new_form[field].value())

        saved_form = DonorProfileForm(instance=self.profile, user=self.user)
        self.assertEqual(saved_form['recent_procedure'].value(), 'yes')
        self.assertEqual(saved_form['blood_infection'].value(), 'no')
        self.assertFalse(saved_form['consent'].value())

    def test_removed_questions_are_not_asked(self):
        self.client.force_login(self.user)

        response = self.client.get('/dashboard/')

        self.assertNotContains(response, 'pregnant')
        self.assertNotContains(response, 'antibiotics')

    def test_health_radio_errors_are_linked_with_aria_describedby(self):
        self.client.force_login(self.user)
        data = self.health_form_data()
        data['action'] = 'save_profile'
        data.pop('recent_procedure')

        response = self.client.post('/dashboard/', data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'aria-describedby="id_recent_procedure_helptext id_recent_procedure_error"',
        )
        self.assertContains(response, 'id="id_recent_procedure_error"')

    def test_consent_is_required(self):
        data = self.health_form_data()
        data.pop('consent')
        form = DonorProfileForm(data=data, user=self.user)

        self.assertFalse(form.is_valid())
        self.assertIn('consent', form.errors)

    def test_each_health_answer_blocks_fit_with_its_reason(self):
        cases = (
            ('recent_procedure', 'Wait after a recent tattoo, piercing or surgery.'),
            ('blood_infection', 'A past hepatitis B, hepatitis C or HIV infection means you cannot donate.'),
        )
        for index, (field, reason) in enumerate(cases):
            profile = make_profile(make_user(f'health-block-{index}'), **{field: True})

            with self.subTest(field=field):
                self.assertIn(reason, profile.profile_problems())
                self.assertFalse(profile.is_fit)
                self.assertFalse(DonorProfile.objects.fit().filter(pk=profile.pk).exists())

    def test_missing_answers_block_fit_and_are_not_public(self):
        profile = self.profile
        profile.health_answered_on = None
        profile.blood_infection = True
        profile.save(update_fields=['health_answered_on', 'blood_infection'])
        reason = 'A past hepatitis B, hepatitis C or HIV infection means you cannot donate.'
        self.assertIn('Answer the health questions.', profile.profile_problems())
        self.assertIn(reason, profile.profile_problems())
        self.assertFalse(profile.is_fit)

        self.client.force_login(make_user('health-viewer'))
        for path in ('/search/', '/requests/', '/dashboard/'):
            with self.subTest(path=path):
                self.assertNotContains(self.client.get(path), reason)

        self.client.force_login(self.user)
        response = self.client.get('/dashboard/')
        self.assertContains(response, 'Have you ever had hepatitis B, hepatitis C or HIV?')
        self.assertContains(response, reason)

    @staticmethod
    def health_form_data():
        return {
            'blood_group': 'A+',
            'department': 'Computer Science and Engineering (CSE)',
            'batch_name': '2025',
            'area': 'Dhanmondi',
            'date_of_birth': '2000-01-15',
            'sex': 'female',
            'weight_kg': 60,
            'district': 'Dhaka',
            'address': 'Test road',
            'recent_procedure': 'no',
            'blood_infection': 'no',
            'consent': 'on',
        }


class DonationHistoryTests(TestCase):
    def test_remove_with_a_bad_id_is_not_found(self):
        user = make_user('bad-id')
        make_profile(user)
        self.client.force_login(user)

        response = self.client.post('/dashboard/', {'action': 'remove_donation', 'donation_id': 'abc'})

        self.assertEqual(response.status_code, 404)

    def setUp(self):
        self.profile = make_profile(make_user('donation-history'))

    def test_saving_and_bulk_deleting_donations_recalculates_latest_date(self):
        first_date = date(2020, 1, 1)
        latest_date = date(2021, 1, 1)
        first = Donation.objects.create(donor=self.profile, date=first_date)
        latest = Donation.objects.create(donor=self.profile, date=latest_date)

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.last_donation_date, latest_date)

        latest.delete()
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.last_donation_date, first_date)

        Donation.objects.filter(pk=first.pk).delete()
        self.profile.refresh_from_db()
        self.assertIsNone(self.profile.last_donation_date)

    def test_historical_donation_before_2000_is_accepted_by_the_model(self):
        historical_date = date(1901, 1, 1)
        Donation.objects.create(donor=self.profile, date=historical_date)

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.last_donation_date, historical_date)

    def test_donation_form_rejects_dates_before_2000(self):
        form = DonationForm(
            data={'date': '1999-12-31', 'location': 'UAP'},
            donor=self.profile,
        )

        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['date'], ['Enter a date from 2000 onwards.'])


class CompatibleSearchAndHomeTests(TestCase):
    def setUp(self):
        for i, group in enumerate(['B+', 'B-', 'O+', 'O-', 'A+']):
            make_profile(make_user(f'cs{i}'), group)

    def groups(self, params):
        response = self.client.get('/search/', params)
        return sorted(p.blood_group for p in response.context['page_obj'].object_list)

    def test_compatible_search(self):
        self.assertEqual(self.groups({'blood_group': 'B+', 'compatible': 'on'}), ['B+', 'B-', 'O+', 'O-'])
        self.assertEqual(self.groups({'blood_group': 'B+'}), ['B+'])

    def test_home_ready_counts_only_visible_and_eligible(self):
        today = timezone.localdate()
        make_profile(make_user('h1'), 'B+', is_hidden=True)
        make_profile(make_user('h2'), 'B+', last_donation_date=today - timedelta(days=10))
        make_profile(make_user('h3'), 'B+', last_donation_date=today - timedelta(days=90))
        response = self.client.get('/')
        counts = dict(response.context['blood_groups'])
        self.assertEqual(counts['B+'], 2)
        self.assertEqual(counts['AB+'], 0)
        self.assertEqual(len(response.context['blood_groups']), 8)

    def test_home_group_tiles_have_spoken_accessible_labels(self):
        response = self.client.get('/')

        self.assertContains(response, 'aria-label="B negative, 1 ready"')
        self.assertContains(response, 'aria-label="AB positive, none yet"')

    def test_search_blood_group_has_spoken_image_label(self):
        response = self.client.get('/search/', {'blood_group': 'B-'})

        self.assertContains(
            response,
            '<span class="blood-type" role="img" aria-label="Blood group B negative">B-</span>',
        )


class BloodRequestViewTests(TestCase):
    def setUp(self):
        self.user = make_user('br1')
        self.other = make_user('br2')

    def test_request_notes_are_visible_only_to_confirmed_members(self):
        note = 'Ward 12, bed 4, call 01812345678'
        make_request(self.user, note=note)
        unconfirmed = make_user('br3')
        unconfirmed.email_verified = False
        unconfirmed.save(update_fields=['email_verified'])

        for user in (None, unconfirmed):
            if user is None:
                self.client.logout()
            else:
                self.client.force_login(user)

            with self.subTest(user=user):
                self.assertNotContains(self.client.get('/requests/'), note)

        self.client.force_login(self.other)
        self.assertContains(self.client.get('/requests/'), note)

    def test_home_search_and_request_list_are_noindex(self):
        for path in ('/', '/search/', '/requests/'):
            with self.subTest(path=path):
                self.assertContains(
                    self.client.get(path),
                    '<meta name="robots" content="noindex">',
                    html=True,
                )

    def test_request_note_help_text_preserves_placeholder(self):
        note_field = BloodRequestForm().fields['note']

        self.assertEqual(note_field.help_text, 'Only confirmed members see this.')
        self.assertEqual(
            note_field.widget.attrs['placeholder'],
            'Patient condition, ward or bed number, best time to call',
        )

    def test_request_blood_group_has_spoken_image_label(self):
        make_request(self.user, 'B-')

        response = self.client.get('/requests/')

        self.assertContains(
            response,
            '<span class="blood-type" role="img" aria-label="Blood group B negative">B-</span>',
        )

    def test_list_shows_only_active_requests(self):
        active = make_request(self.user, 'A+')
        make_request(self.user, 'A+', status=BloodRequest.FULFILLED)
        make_request(self.user, 'A+', days=-1)
        make_request(self.user, 'B+')
        response = self.client.get('/requests/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<h2 class="visually-hidden">Open requests</h2>')
        self.assertEqual(len(response.context['blood_requests']), 2)
        self.assertIn(active, response.context['blood_requests'])
        response = self.client.get('/requests/', {'blood_group': 'A+'})
        self.assertEqual(list(response.context['blood_requests']), [active])

    def test_owner_can_close_an_expired_request_from_the_dashboard(self):
        expired = make_request(self.user, days=-1)
        self.client.force_login(self.other)
        response = self.client.get('/requests/')
        self.assertNotContains(response, f'Call {expired.contact_phone}')

        self.client.force_login(self.user)
        response = self.client.get('/dashboard/')
        self.assertContains(response, 'Expired')
        self.assertContains(response, 'Mark fulfilled')
        self.assertContains(response, 'Cancel request')
        self.assertNotContains(response, f'Call {expired.contact_phone}')

        response = self.client.post(
            f'/requests/{expired.pk}/close/',
            {'status': 'fulfilled'},
        )

        self.assertRedirects(response, '/requests/')
        expired.refresh_from_db()
        self.assertEqual(expired.status, BloodRequest.FULFILLED)

    def test_create_requires_login_and_creates(self):
        self.assertRedirects(self.client.get('/requests/new/'), '/login/?next=/requests/new/')
        self.client.force_login(self.user)
        data = {
            'blood_group': 'O+', 'component': 'whole', 'units': 2, 'hospital': 'DMCH', 'area': 'Uttara',
            'needed_by': (timezone.localdate() + timedelta(days=2)).isoformat(),
            'contact_phone': '01712345678', 'note': '',
        }
        response = self.client.post('/requests/new/', data)
        created = BloodRequest.objects.get()
        self.assertRedirects(response, f'/requests/{created.pk}/')
        self.assertEqual(created.requester, self.user)

    def test_formatted_request_contact_phone_is_stored_normalized(self):
        self.client.force_login(self.user)
        data = self.request_data()
        data['contact_phone'] = '+880 1712-345-678'

        response = self.client.post('/requests/new/', data)

        created = BloodRequest.objects.get()
        self.assertRedirects(response, f'/requests/{created.pk}/')
        self.assertEqual(created.contact_phone, '+8801712345678')

    def test_requester_cannot_have_more_than_three_open_requests(self):
        for blood_group in ('A+', 'B+', 'O+'):
            make_request(self.user, blood_group)
        self.client.force_login(self.user)

        response = self.client.post('/requests/new/', self.request_data())

        self.assertContains(response, 'You can have 3 open requests at a time.')

    def test_duplicate_group_hospital_and_date_are_rejected_case_insensitively(self):
        existing = make_request(self.user, 'B+', days=4)
        self.client.force_login(self.user)

        response = self.client.post(
            '/requests/new/',
            self.request_data('B+', 'dmch', existing.needed_by),
        )

        self.assertContains(response, 'You already posted this request.')

    def test_form_excludes_its_own_request_from_limit_and_duplicate_checks(self):
        existing = make_request(self.user, 'B+', days=4)
        make_request(self.user, 'O+', days=3)
        make_request(self.user, 'A+', days=2)
        form = BloodRequestForm(
            self.request_data('B+', 'dmch', existing.needed_by),
            instance=existing,
            user=self.user,
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_closing_a_request_frees_a_place(self):
        requests = [
            make_request(self.user, group)
            for group in ('A+', 'B+', 'O+')
        ]
        self.client.force_login(self.user)
        self.client.post(
            f'/requests/{requests[0].pk}/close/',
            {'status': 'fulfilled'},
        )

        response = self.client.post(
            '/requests/new/',
            self.request_data('AB+', 'New Hospital'),
        )

        created = BloodRequest.objects.get(hospital='New Hospital')
        self.assertRedirects(response, f'/requests/{created.pk}/')
        self.assertEqual(
            BloodRequest.objects.active().filter(requester=self.user).count(),
            3,
        )

    def request_data(self, blood_group='AB+', hospital='New Hospital', needed_by=None):
        return {
            'blood_group': blood_group,
            'component': 'whole',
            'units': 1,
            'hospital': hospital,
            'area': 'Uttara',
            'needed_by': (needed_by or timezone.localdate() + timedelta(days=2)).isoformat(),
            'contact_phone': '01712345678',
            'note': '',
        }

    def test_form_date_bounds(self):
        today = timezone.localdate()
        base = {
            'blood_group': 'O+', 'component': 'whole', 'units': 1, 'hospital': 'DMCH', 'area': 'Uttara',
            'contact_phone': '01712345678',
        }
        for days, ok in ((-1, False), (0, True), (60, True), (61, False)):
            with self.subTest(days=days):
                form = BloodRequestForm({**base, 'needed_by': today + timedelta(days=days)})
                self.assertEqual(form.is_valid(), ok, form.errors)

    def test_close(self):
        req = make_request(self.user)
        url = f'/requests/{req.pk}/close/'
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 405)

        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, {'status': 'fulfilled'}).status_code, 404)

        self.client.force_login(self.user)
        self.client.post(url, {'status': 'bogus'})
        req.refresh_from_db()
        self.assertEqual(req.status, BloodRequest.OPEN)

        self.assertRedirects(
            self.client.post(url, {'status': 'fulfilled', 'next': 'dashboard'}),
            '/dashboard/',
        )
        req.refresh_from_db()
        self.assertEqual(req.status, BloodRequest.FULFILLED)

    def test_close_redirects_to_list(self):
        req = make_request(self.user)
        self.client.force_login(self.user)
        response = self.client.post(f'/requests/{req.pk}/close/', {'status': 'cancelled'})
        self.assertRedirects(response, '/requests/')

    def test_dashboard_matching_requests(self):
        donor_user = make_user('br3')
        make_profile(donor_user, 'O+')
        match = make_request(self.user, 'A+')       # O+ can give to A+
        make_request(self.user, 'B-')               # O+ cannot give to B-
        make_request(donor_user, 'A+')              # own request excluded
        self.client.force_login(donor_user)
        response = self.client.get('/dashboard/')
        self.assertEqual(list(response.context['matching_requests']), [match])


class ScreenTextTests(TestCase):
    def test_dashboard_phone_does_not_wrap(self):
        user = make_user('screen-phone')
        make_profile(user)
        self.client.force_login(user)

        self.assertContains(self.client.get('/dashboard/'), '<dd class="facts-phone">01712345678</dd>')


    def test_login_sentence_is_only_for_visitors(self):
        self.assertContains(self.client.get('/search/'), 'Log in to see phone numbers.')
        self.client.force_login(make_user('screen-member'))
        self.assertNotContains(self.client.get('/search/'), 'Log in to see phone numbers.')

    def test_home_stats_with_no_donors(self):
        self.assertContains(self.client.get('/'), 'No donors are listed yet.')

    def test_home_stats_use_singular_and_plural(self):
        make_profile(make_user('screen-one'))
        self.assertContains(self.client.get('/'), 'So far 1 member has joined, 1 of them is listed as a donor,')
        make_profile(make_user('screen-two'))
        self.assertContains(self.client.get('/'), 'So far 2 members have joined, 2 of them are listed as donors,')

    def test_unconfirmed_member_is_not_told_they_are_listed(self):
        owner = make_user('screen-owner')
        make_request(owner)
        user = make_user('screen-unconfirmed')
        user.email_verified = False
        user.save(update_fields=['email_verified'])
        make_profile(user)
        self.client.force_login(user)

        dashboard = self.client.get('/dashboard/')
        self.assertContains(dashboard, 'Confirm your email to appear in search.')
        self.assertNotContains(dashboard, "You're listed in search")
        self.assertContains(self.client.get('/requests/'), 'Confirm your email to see who to call.')


class AreaTests(TestCase):
    def test_areas_are_sorted_with_other_last(self):
        names = [value for value, _ in DonorProfile.AREA_CHOICES]
        self.assertEqual(names[:-1], sorted(names[:-1]))
        self.assertEqual(names[-1], 'Other')

    def test_new_areas_can_be_saved_and_searched(self):
        for area in ('Mohakhali', 'Other'):
            with self.subTest(area=area):
                user = make_user(f'area-{area}')
                make_profile(user, area=area).full_clean()
                blood_request = make_request(user)
                blood_request.area = area
                blood_request.full_clean()

                found = self.client.get('/search/', {'area': area}).context['page_obj']

                self.assertEqual([donor.user for donor in found], [user])


class BloodComponentTests(TestCase):
    def test_platelet_requests_match_the_same_group_only(self):
        requester = make_user('part-requester')
        whole = make_request(requester, 'A+')
        platelets = make_request(requester, 'A+', component='platelets')
        donor = make_user('part-o-negative')
        make_profile(donor, 'O-')
        self.client.force_login(donor)

        matching = list(self.client.get('/dashboard/').context['matching_requests'])

        self.assertIn(whole, matching)
        self.assertNotIn(platelets, matching)
        same_group = make_user('part-a-positive')
        make_profile(same_group, 'A+')
        self.client.force_login(same_group)
        self.assertIn(platelets, self.client.get('/dashboard/').context['matching_requests'])

    def test_card_shows_component_without_a_donor_list_for_plasma(self):
        make_request(make_user('part-plasma'), 'AB+', component='plasma')

        response = self.client.get('/requests/')

        self.assertContains(response, 'Plasma')
        self.assertContains(response, 'Ask the hospital which groups can donate')
        self.assertNotContains(response, 'AB+, AB-, A+')


class NeededTimeTests(TestCase):
    def test_card_shows_the_time_and_same_day_requests_are_ordered(self):
        user = make_user('time-user')
        no_time = make_request(user, 'A+')
        late = make_request(user, 'B+', needed_time=time(18, 30))
        early = make_request(user, 'O+', needed_time=time(9, 0))

        response = self.client.get('/requests/')

        self.assertEqual(list(response.context['blood_requests']), [early, late, no_time])
        self.assertContains(response, 'at 6:30 PM')

    def test_a_past_time_today_is_refused(self):
        now = timezone.make_aware(datetime(2030, 5, 5, 14, 0))
        data = {
            'blood_group': 'O+', 'component': 'whole', 'units': 1, 'hospital': 'DMCH', 'area': 'Uttara',
            'needed_by': '2030-05-05', 'contact_phone': '01712345678',
        }
        with patch('django.utils.timezone.now', return_value=now):
            self.assertIn('needed_time', BloodRequestForm({**data, 'needed_time': '13:59'}).errors)
            self.assertTrue(BloodRequestForm({**data, 'needed_time': '14:01'}).is_valid())


class RequestEditTests(TestCase):
    def setUp(self):
        self.owner = make_user('edit-owner')
        self.request = make_request(self.owner, 'A+', days=-2)
        self.url = f'/requests/{self.request.pk}/edit/'

    def data(self, **changes):
        return {
            'blood_group': 'A+', 'component': 'whole', 'units': 3, 'hospital': 'DMCH', 'area': 'Uttara',
            'needed_by': (timezone.localdate() + timedelta(days=2)).isoformat(),
            'contact_phone': '01712345678', 'note': '', **changes,
        }

    def test_owner_revives_an_expired_request(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get('/dashboard/'), self.url)
        self.assertContains(self.client.get(self.url), 'Edit your request')

        self.client.post(self.url, self.data())

        self.request.refresh_from_db()
        self.assertEqual(self.request.units, 3)
        self.assertTrue(self.request.is_active)

    def test_reviving_respects_the_open_request_limit(self):
        for group in ('B+', 'O+', 'AB+'):
            make_request(self.owner, group)
        self.client.force_login(self.owner)

        response = self.client.post(self.url, self.data())

        self.assertContains(response, 'You can have 3 open requests at a time.')

    def test_others_and_closed_requests_are_not_found(self):
        self.client.force_login(make_user('edit-other'))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.request.status = BloodRequest.CANCELLED
        self.request.save()
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_unconfirmed_owner_is_redirected(self):
        self.owner.email_verified = False
        self.owner.save(update_fields=['email_verified'])
        self.client.force_login(self.owner)

        self.assertRedirects(self.client.get(self.url), '/dashboard/')


class RequestSharingTests(TestCase):
    def setUp(self):
        self.owner = make_user('share-owner', phone='01799999999')
        self.request = make_request(self.owner, 'B+', note='Ward 6 bed 12')
        self.url = f'/requests/{self.request.pk}/'

    def test_visitor_page_has_no_private_details(self):
        response = self.client.get(self.url)

        self.assertContains(response, '<meta property="og:title" content="Blood needed: B+">')
        self.assertContains(response, 'B+ whole blood or red cells needed')
        for private in (self.owner.full_name, '01799999999', '01712345678', 'Ward 6'):
            self.assertNotContains(response, private)

    def test_share_link_holds_the_absolute_url(self):
        response = self.client.get(self.url)

        self.assertIn('https://wa.me/?text=', response.context['share_url'])
        self.assertIn(quote(f'http://testserver{self.url}', safe=''), response.context['share_url'])

    def test_closed_request_hides_contacts_from_other_members(self):
        self.request.status = BloodRequest.FULFILLED
        self.request.save()
        self.client.force_login(make_user('share-member'))

        response = self.client.get(self.url)

        self.assertContains(response, 'Fulfilled')
        for private in ('01712345678', 'Ward 6', 'Share on WhatsApp'):
            self.assertNotContains(response, private)

    def test_suspended_requester_page_is_not_found(self):
        self.owner.is_active = False
        self.owner.save(update_fields=['is_active'])

        self.assertEqual(self.client.get(self.url).status_code, 404)


class ReportModelTests(TestCase):
    def setUp(self):
        self.reporter = make_user('report-reporter')
        self.target_user = make_user('report-target')
        self.donor = make_profile(self.target_user)
        self.request = make_request(self.target_user)

    def test_a_report_needs_exactly_one_target(self):
        for targets in ({}, {'donor': self.donor, 'blood_request': self.request}):
            with self.subTest(targets=list(targets)):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Report.objects.create(reporter=self.reporter, reason='x', **targets)

    def test_report_outlives_its_reporter_but_not_its_target(self):
        report = Report.objects.create(reporter=self.reporter, donor=self.donor, reason='x')
        self.reporter.delete()
        report.refresh_from_db()
        self.assertIsNone(report.reporter)
        self.target_user.delete()
        self.assertFalse(Report.objects.exists())

    def test_admin_list_searches_the_reason(self):
        Report.objects.create(reporter=self.reporter, donor=self.donor, reason='wrong number')
        admin_user = User.objects.create_superuser(
            'report-admin', 'report-admin@uap-bd.edu', 'safe-test-password', full_name='Admin', phone='01712345678',
        )
        self.client.force_login(admin_user)

        response = self.client.get('/admin/donors/report/', {'q': 'wrong'})

        self.assertContains(response, 'Report #')


@override_settings(CONTACT_EMAIL='moderator@uap-bd.edu')
class ReportFlowTests(TestCase):
    def setUp(self):
        self.reporter = make_user('flow-reporter')
        self.target_user = make_user('flow-target', phone='01799999999')
        self.donor = make_profile(self.target_user)
        self.request = make_request(self.target_user)
        self.urls = (f'/report/donor/{self.donor.pk}/', f'/report/request/{self.request.pk}/')

    def test_members_can_report_a_donor_and_a_request(self):
        self.client.force_login(self.reporter)
        self.assertContains(self.client.get('/search/'), self.urls[0])
        self.assertContains(self.client.get('/requests/'), self.urls[1])

        for url in self.urls:
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), 'Send report')
                response = self.client.post(url, {'reason': 'Wrong number 01788888888'}, follow=True)
                self.assertContains(response, 'Report sent. A moderator will look at it.')

        self.assertEqual(Report.objects.count(), 2)
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn('/admin/donors/report/', mail.outbox[0].body)
        self.assertNotIn('017', mail.outbox[0].body)

    def test_one_report_per_target_per_day(self):
        self.client.force_login(self.reporter)
        self.client.post(self.urls[0], {'reason': 'first'})

        response = self.client.post(self.urls[0], {'reason': 'second'}, follow=True)

        self.assertContains(response, 'You already reported this today.')
        self.assertEqual(Report.objects.count(), 1)

    def test_visitors_and_unconfirmed_members_cannot_report(self):
        for url in self.urls:
            self.assertRedirects(self.client.get(url), f'/login/?next={url}')
        self.reporter.email_verified = False
        self.reporter.save(update_fields=['email_verified'])
        self.client.force_login(self.reporter)
        for url in self.urls:
            self.assertRedirects(self.client.post(url, {'reason': 'x'}), '/dashboard/')
        self.assertFalse(Report.objects.exists())

    def test_a_failed_email_still_saves_the_report(self):
        self.client.force_login(self.reporter)
        with patch('donors.emails.send_mail', side_effect=OSError('down')), self.assertLogs('donors.emails'):
            response = self.client.post(self.urls[0], {'reason': 'x'})

        self.assertRedirects(response, '/search/')
        self.assertEqual(Report.objects.count(), 1)


class ModeratorAdminTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            'mod-admin', 'mod-admin@uap-bd.edu', 'safe-test-password', full_name='Admin', phone='01712345678',
        )
        self.member = make_user('mod-member')
        donor = make_profile(self.member, weight_kg=77)
        Donation.objects.create(donor=donor, date=date(2020, 1, 1))
        self.client.force_login(self.admin_user)

    def test_admin_lists_search(self):
        for url, term in (
            ('/admin/donors/user/', 'mod-member'),
            ('/admin/donors/donorprofile/', 'mod-member'),
            ('/admin/donors/donation/', 'mod-member'),
        ):
            with self.subTest(url=url):
                response = self.client.get(url, {'q': term})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context['cl'].result_count, 1)

    def test_donor_list_shows_no_health_details(self):
        columns = admin.site.get_model_admin(DonorProfile).list_display

        self.assertFalse(
            {'date_of_birth', 'weight_kg', 'recent_procedure', 'blood_infection'} & set(columns)
        )

    def test_suspend_and_restore_skip_staff(self):
        for action, active in (('suspend_accounts', False), ('restore_accounts', True)):
            self.client.post('/admin/donors/user/', {
                'action': action, '_selected_action': [self.member.pk, self.admin_user.pk],
            })
            self.member.refresh_from_db()
            self.admin_user.refresh_from_db()
            self.assertEqual(self.member.is_active, active)
            self.assertTrue(self.admin_user.is_active)


class PolicyWordingTests(TestCase):
    def test_privacy_notice_covers_health_data_and_who_sees_it(self):
        response = self.client.get('/privacy/')

        for words in (
            'Health answers', 'date of birth', 'second phone number', 'Reports',
            'scrambled form of your IP address', 'Members with a confirmed email', 'Backup copies',
        ):
            self.assertContains(response, words)
        self.assertNotContains(response, 'Signed-in members')

    def test_terms_and_help_describe_the_current_rules(self):
        self.assertContains(self.client.get('/terms/'), '@uap-bd.edu')
        help_page = self.client.get('/help/')
        for words in ('confirm your address', 'Share on WhatsApp', 'Edit request', 'Report a problem', 'Change password'):
            self.assertContains(help_page, words)


class EndToEndTests(TestCase):
    password = 'abcdefgh'

    def register(self, client, uap_id, email, phone):
        return client.post('/register/', {
            'uap_id': uap_id, 'full_name': f'Person {uap_id}', 'email': email, 'phone': phone,
            'password1': self.password, 'password2': self.password,
        })

    def confirm_from_inbox(self, client):
        link = re.search(r'http://testserver(/confirm-email/\S+)', mail.outbox[-1].body)[1]
        self.assertRedirects(client.post(link), '/dashboard/')

    def test_from_sign_up_to_a_shared_contact(self):
        cache.clear()
        donor, member, visitor = Client(), Client(), Client()
        refused = self.register(donor, 'e2e-donor', 'donor@gmail.com', '01711111111')
        self.assertContains(refused, 'Use your university email address')
        self.assertFalse(User.objects.exists())

        # a confirmed donor already exists, so there is a phone the new account must not see yet
        other = make_user('e2e-other', phone='01733333333')
        make_profile(other, 'O+')
        self.register(donor, 'e2e-donor', 'donor@uap-bd.edu', '01711111111')
        self.assertNotContains(donor.get('/search/'), '01733333333')
        self.confirm_from_inbox(donor)
        self.assertContains(donor.get('/search/'), '01733333333')

        donor.post('/dashboard/', {
            'action': 'save_profile', 'blood_group': 'B+', 'department': 'Pharmacy', 'batch_name': 'Batch 42',
            'area': 'Mohakhali', 'date_of_birth': '1999-03-04', 'sex': 'female', 'weight_kg': 63,
            'district': 'Sylhet', 'address': 'House 9, Secret Lane', 'second_phone': '01722222222',
            'recent_procedure': 'no',
            'blood_infection': 'no', 'consent': 'on',
        })
        self.assertTrue(DonorProfile.objects.listed().filter(user__uap_id='e2e-donor').exists())
        response = donor.post('/requests/new/', {
            'blood_group': 'A+', 'component': 'whole', 'units': 1, 'hospital': 'DMCH', 'area': 'Shahbag',
            'needed_by': (timezone.localdate() + timedelta(days=1)).isoformat(),
            'contact_phone': '01744444444', 'note': 'Ward 3',
        })
        request_url = response['Location']

        self.register(member, 'e2e-member', 'member@uap-bd.edu', '01755555555')
        self.confirm_from_inbox(member)
        search = member.get('/search/', {'q': 'Person e2e-donor'})
        for shown in ('01711111111', '01722222222', 'batch Batch 42'):
            self.assertContains(search, shown)
        detail = member.get(request_url)
        for shown in ('01744444444', 'Person e2e-donor', 'Ward 3'):
            self.assertContains(detail, shown)
        for page in (search, detail, member.get('/')):
            for private in ('1999-03-04', 'March 4', 'Secret Lane', 'Sylhet', '>63<', 'donor@uap-bd.edu'):
                self.assertNotContains(page, private)

        public = visitor.get('/search/', {'q': 'Person e2e-donor'})
        self.assertContains(public, 'Person e2e-donor')
        self.assertContains(public, 'Pharmacy')
        for hidden in ('Batch 42', '01711111111', '01722222222', 'Secret Lane'):
            self.assertNotContains(public, hidden)
        for hidden in ('01744444444', 'Person e2e-donor', 'Ward 3'):
            self.assertNotContains(visitor.get(request_url), hidden)


class AdminAddUserTests(TestCase):
    def test_superuser_can_open_the_add_page_and_add_a_user(self):
        admin_user = User.objects.create_superuser(
            'add-admin', 'add-admin@uap-bd.edu', 'safe-test-password', full_name='Admin', phone='01712345678',
        )
        self.client.force_login(admin_user)
        self.assertEqual(self.client.get('/admin/donors/user/add/').status_code, 200)

        response = self.client.post('/admin/donors/user/add/', {
            'uap_id': 'added-user', 'full_name': 'Added', 'email': 'added@uap-bd.edu', 'phone': '01712345678',
            'usable_password': 'true', 'password1': 'abcdefgh', 'password2': 'abcdefgh',
        })

        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.get(uap_id='added-user').check_password('abcdefgh'))


class OldEmailAccountTests(TestCase):
    def setUp(self):
        self.user = make_user('old-email')  # an account made before the university-email rule
        self.client.force_login(self.user)

    def post(self, **changes):
        data = {'full_name': 'New Name', 'phone': '01712345678', 'email': self.user.email, **changes}
        return self.client.post('/account/', data)

    def test_name_can_change_while_the_old_email_stays_confirmed(self):
        self.assertRedirects(self.post(), '/account/')
        self.user.refresh_from_db()
        self.assertEqual(self.user.full_name, 'New Name')
        self.assertTrue(self.user.email_verified)

    def test_a_new_email_must_still_be_a_university_one(self):
        response = self.post(email='other@gmail.com')

        self.assertContains(response, 'Use your university email address')


class DepartmentTests(TestCase):
    def test_departments_are_flat_and_existing_saved_values_remain_valid(self):
        field = DonorProfileForm().fields['department']
        html = str(DonorProfileForm()['department'])
        choices = DonorProfile._meta.get_field('department').choices

        self.assertEqual(
            [value for value, _ in choices],
            [
                'Computer Science and Engineering (CSE)', 'Civil Engineering (CE)',
                'Electrical and Electronic Engineering (EEE)', 'Architecture',
                'Business Administration', 'English', 'Law and Human Rights', 'Pharmacy',
            ],
        )
        self.assertNotIn('<optgroup', html)
        self.assertNotIn('School of', html)
        self.assertFalse(field.valid_value('Mathematics'))

        profile = make_profile(make_user('dept-saved'), department='Pharmacy')
        form = DonorProfileForm(data={
            'blood_group': 'A+',
            'department': profile.department,
            'batch_name': '2025',
            'area': 'Dhanmondi',
            'date_of_birth': '2000-01-15',
            'sex': 'male',
            'weight_kg': '60',
            'district': 'Dhaka',
            'address': 'Test road',
            'recent_procedure': 'no',
            'blood_infection': 'no',
            'consent': 'on',
        }, instance=profile)

        self.assertTrue(form.is_valid(), form.errors)

    def test_old_department_names_are_converted(self):
        migration = import_module('donors.migrations.0015_convert_department_names')
        old = make_profile(make_user('dept-old'), department='Computer Science')
        unknown = make_profile(make_user('dept-unknown'), department='Mathematics')

        migration.convert(apps, None)

        old.refresh_from_db()
        unknown.refresh_from_db()
        self.assertEqual(old.department, 'Computer Science and Engineering (CSE)')
        self.assertEqual(unknown.department, 'Mathematics')


class RequiredFieldTests(TestCase):
    def assert_browser_checks(self, response):
        html = response.content.decode()
        form = html[html.index('Fields marked'):]
        self.assertNotIn('novalidate', form[:form.index('</form>')])
        self.assertIn('class="required-mark" aria-hidden="true"', form)

    def test_sign_up_marks_and_requires_every_field(self):
        response = self.client.get('/register/')

        self.assert_browser_checks(response)
        for name in ('uap_id', 'full_name', 'email', 'phone', 'password1', 'password2'):
            self.assertRegex(response.content.decode(), rf'<input[^>]*name="{name}"[^>]*\brequired\b')

    def test_donor_form_requires_all_but_the_optional_fields(self):
        self.client.force_login(make_user('required-donor'))
        response = self.client.get('/dashboard/')
        html = response.content.decode()

        self.assert_browser_checks(response)
        for name in (
            'blood_group', 'department', 'batch_name', 'area', 'date_of_birth', 'sex', 'weight_kg',
            'district', 'address', 'recent_procedure', 'blood_infection', 'consent',
        ):
            with self.subTest(name=name):
                self.assertRegex(html, rf'<(?:input|select)[^>]*name="{name}"[^>]*\brequired\b')
        for name in ('second_phone', 'previous_donation'):
            tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', html)[0]
            self.assertNotRegex(tag, r'\brequired\b')


class DistrictSearchTests(TestCase):
    def data(self, district):
        return {
            'blood_group': 'A+', 'department': 'Pharmacy', 'batch_name': '2026', 'area': 'Dhanmondi',
            'date_of_birth': '2000-01-15', 'sex': 'male', 'weight_kg': 60, 'district': district,
            'address': 'Test road', 'recent_procedure': 'no', 'blood_infection': 'no', 'consent': 'on',
        }

    def test_district_is_a_text_box_with_all_64_suggestions(self):
        html = str(DonorProfileForm()['district'])

        self.assertIn('type="search"', html)
        self.assertIn('list="district-options"', html)
        self.assertIn('<datalist id="district-options">', html)
        self.assertEqual(html.count('<option '), 64)
        self.assertIn('<option value="Cox&#x27;s Bazar"></option>', html)

    def test_typed_district_is_saved_with_the_listed_spelling(self):
        for typed, saved in (('dhaka', 'Dhaka'), ('  CUMILLA ', 'Cumilla'), ("cox's bazar", "Cox's Bazar")):
            with self.subTest(typed=typed):
                form = DonorProfileForm(data=self.data(typed))

                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.cleaned_data['district'], saved)

    def test_a_name_outside_the_list_is_refused(self):
        for typed in ('Atlantis', 'Dhak', ''):
            with self.subTest(typed=typed):
                self.assertIn('district', DonorProfileForm(data=self.data(typed)).errors)


class BusySiteTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_settings_survive_busy_moments_and_a_silent_mail_server(self):
        code = (
            "import Bloodseream.settings as s; "
            "print(s.MAILERS['default']['OPTIONS']['timeout'], s.DATABASES['default']['OPTIONS'], "
            "s.CACHES['default']['OPTIONS']['MAX_ENTRIES'])"
        )
        env = {**os.environ, 'DEBUG': 'True', 'EMAIL_HOST': 'smtp.example.com'}
        env.pop('DATABASE_URL', None)
        output = subprocess.run(
            [sys.executable, '-c', code], cwd=settings.BASE_DIR, env=env, capture_output=True, text=True, check=True,
        ).stdout

        self.assertEqual(output.strip(), "10 {'transaction_mode': 'IMMEDIATE', 'timeout': 20} 100000")

    def test_a_lock_survives_hundreds_of_other_entries(self):
        locked = make_key('login-user-ip', 'victim')
        for _ in range(5):
            record(locked, 900)
        for number in range(400):
            record(make_key('login-user-ip', f'other-{number}'), 900)

        self.assertTrue(over_limit(locked, 5))

    def test_attempts_are_reserved_up_to_the_limit_and_can_be_given_back(self):
        key = make_key('test', 'reserve')

        self.assertEqual([reserve(key, 2, 60) for _ in range(3)], [True, True, False])
        release(key, 60)
        self.assertTrue(reserve(key, 2, 60))

    def test_successful_logins_do_not_use_up_the_limit(self):
        user = make_user('busy-login')

        for _ in range(8):
            self.assertTrue(self.client.login(username=user.uap_id, password='safe-test-password'))
            self.client.logout()
            response = self.client.post('/login/', {'username': user.uap_id, 'password': 'safe-test-password'})
            self.assertEqual(response.status_code, 302)
            self.client.logout()

    def test_a_sign_up_that_lands_twice_shows_the_form_instead_of_crashing(self):
        original = RegisterForm.save

        def someone_got_there_first(form, *args, **kwargs):
            make_user('twice').__class__.objects.filter(uap_id='twice').update(email='twice@uap-bd.edu')
            return original(form, *args, **kwargs)

        with patch.object(RegisterForm, 'save', someone_got_there_first):
            response = self.client.post('/register/', {
                'uap_id': 'twice', 'full_name': 'Twice', 'email': 'twice@uap-bd.edu', 'phone': '01712345678',
                'password1': 'abcdefgh', 'password2': 'abcdefgh',
            })

        self.assertContains(response, 'This UAP ID is already registered.')
        self.assertEqual(User.objects.filter(uap_id='twice').count(), 1)


class LongListTests(TestCase):
    def test_requests_are_shown_twenty_to_a_page_and_keep_the_filter(self):
        user = make_user('pages-user')
        for _ in range(25):
            make_request(user, 'A+')

        first = self.client.get('/requests/', {'blood_group': 'A+'})
        second = self.client.get('/requests/', {'blood_group': 'A+', 'page': 2})

        self.assertEqual(len(first.context['blood_requests']), 20)
        self.assertEqual(len(second.context['blood_requests']), 5)
        self.assertContains(first, 'href="?blood_group=A%2B&amp;page=2"')
        shown = {r.pk for r in first.context['blood_requests']} | {r.pk for r in second.context['blood_requests']}
        self.assertEqual(len(shown), 25)

    def test_home_does_not_query_each_requester(self):
        for number in range(3):
            make_request(make_user(f'home-{number}'))
        self.client.force_login(make_user('home-viewer'))

        with CaptureQueriesContext(connection) as queries:
            self.client.get('/')

        single_user = [q for q in queries if 'FROM "donors_user" WHERE "donors_user"."id" = ' in q['sql']]
        self.assertEqual(len(single_user), 1)  # only the signed-in member

    def test_dashboard_shows_ten_donations_until_all_are_asked_for(self):
        user = make_user('history-user')
        donor = make_profile(user)
        for number in range(15):
            Donation.objects.create(donor=donor, date=date(2010, 1, 1) + timedelta(days=100 * number))
        self.client.force_login(user)

        short = self.client.get('/dashboard/')
        full = self.client.get('/dashboard/?history=all')

        self.assertEqual(len(short.context['donations']), 10)
        self.assertContains(short, 'Show all 15 donations')
        self.assertContains(short, '<dt>Total donations</dt><dd>15</dd>')
        self.assertEqual(len(full.context['donations']), 15)
        self.assertNotContains(full, 'Show all 15 donations')


class DonationPaddingTests(TestCase):
    def setUp(self):
        self.donor = make_profile(make_user('pad-user'), date_of_birth=date(2000, 1, 1))

    def record(self, when):
        form = DonationForm({'date': when, 'location': 'x'}, donor=self.donor)
        if form.is_valid():
            donation = form.save(commit=False)
            donation.donor = self.donor
            donation.save()
            self.donor.refresh_from_db()
        return form

    def test_entries_must_be_a_rest_period_apart(self):
        self.assertTrue(self.record(date(2020, 5, 5)).is_valid())
        for close in (date(2020, 5, 5), date(2020, 5, 6), date(2020, 8, 2), date(2020, 2, 6)):
            with self.subTest(close=close):
                self.assertIn('date', self.record(close).errors)
        self.assertTrue(self.record(date(2020, 8, 3)).is_valid())
        self.assertTrue(self.record(date(2020, 2, 5)).is_valid())

    def test_no_donation_before_the_donor_was_18(self):
        self.assertIn('date', self.record(date(2017, 12, 31)).errors)
        self.assertTrue(self.record(date(2018, 1, 1)).is_valid())

    def test_joining_with_a_childhood_donation_is_refused(self):
        data = {
            'blood_group': 'A+', 'department': 'Pharmacy', 'batch_name': '2026', 'area': 'Dhanmondi',
            'date_of_birth': '2000-01-01', 'sex': 'male', 'weight_kg': 60, 'district': 'Dhaka',
            'address': 'Test road', 'recent_procedure': 'no', 'blood_infection': 'no', 'consent': 'on',
            'previous_donation': '2015-06-01',
        }

        self.assertIn('previous_donation', DonorProfileForm(data=data).errors)


class DeleteAndAdminCostTests(TestCase):
    def donor_with_history(self, tag, count):
        donor = make_profile(make_user(tag))
        Donation.objects.bulk_create(
            [Donation(donor=donor, date=date(2001, 1, 1) + timedelta(days=n)) for n in range(count)]
        )
        return donor

    def test_deleting_an_account_does_not_query_per_donation(self):
        donor = self.donor_with_history('delete-many', 80)

        with CaptureQueriesContext(connection) as queries:
            donor.user.delete()

        self.assertLess(len(queries), 40)
        self.assertFalse(Donation.objects.exists())

    def test_deleting_single_or_bulk_donations_still_moves_the_last_date(self):
        donor = self.donor_with_history('delete-some', 3)
        Donation.objects.create(donor=donor, date=date(2020, 1, 1))
        Donation.objects.filter(date=date(2020, 1, 1)).delete()
        donor.refresh_from_db()
        self.assertEqual(donor.last_donation_date, date(2001, 1, 3))
        donor.donations.get(date=date(2001, 1, 3)).delete()
        donor.refresh_from_db()
        self.assertEqual(donor.last_donation_date, date(2001, 1, 2))

    def test_admin_pages_do_not_load_every_donor(self):
        moderator = User.objects.create_superuser(
            'cost-admin', 'cost-admin@uap-bd.edu', 'safe-test-password', full_name='Admin', phone='01712345678',
        )
        donors = [make_profile(make_user(f'cost-{n}')) for n in range(30)]
        report = Report.objects.create(reporter=moderator, donor=donors[0], reason='x')
        for donor in donors:
            create_confirmation(donor.user, donors[(donors.index(donor) + 1) % 30])
        donation = Donation.objects.create(donor=donors[0])
        self.client.force_login(moderator)

        for url in (
            f'/admin/donors/report/{report.pk}/change/',
            f'/admin/donors/donation/{donation.pk}/change/',
            f'/admin/donors/confirmation/{Confirmation.objects.first().pk}/change/',
            '/admin/donors/confirmation/',
        ):
            with self.subTest(url=url), CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url).status_code, 200)
                self.assertLess(len(queries), 20)

    def test_open_requests_have_an_index(self):
        self.assertIn(
            ['status', 'needed_by'],
            [index.fields for index in BloodRequest._meta.indexes],
        )


class InfoPageTests(TestCase):
    def test_help_terms_privacy_render_and_are_linked(self):
        for name in ('help', 'terms', 'privacy'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        footer = self.client.get(reverse('home')).content.decode()
        for name in ('help', 'terms', 'privacy'):
            self.assertIn(f'href="{reverse(name)}"', footer)


class SeedDemoTests(TestCase):
    @override_settings(DEBUG=True)
    def test_seed_demo_is_repeatable_and_creates_expected_data(self):
        call_command('seed_demo')
        call_command('seed_demo')

        self.assertEqual(User.objects.count(), 11)
        self.assertEqual(DonorProfile.objects.count(), 10)
        self.assertEqual(Donation.objects.count(), 6)
        self.assertEqual(BloodRequest.objects.count(), 3)

        hidden_user = User.objects.get(uap_id='20101010')
        self.assertTrue(hidden_user.donor_profile.is_hidden)
        self.assertFalse(DonorProfile.objects.filter(user__uap_id='20101011').exists())

        user = User.objects.get(uap_id='20101003')
        self.assertEqual(user.email, '20101003@example.com')
        self.assertEqual(user.phone, '01710000003')
        self.assertTrue(user.check_password('demo-pass-482!'))

        donation = Donation.objects.get(donor__user__uap_id='20101003')
        self.assertEqual(donation.location, 'UAP Blood Bank Center')
        self.assertEqual(donation.date, timezone.localdate() - timedelta(days=30))

        female_ids = {'20101001', '20101003', '20101005', '20101007', '20101009'}
        for profile in DonorProfile.objects.select_related('user'):
            self.assertEqual(profile.date_of_birth, date(2000, 1, 15))
            self.assertEqual(profile.sex, 'female' if profile.user.uap_id in female_ids else 'male')
            self.assertEqual(profile.weight_kg, 60)
            self.assertEqual(profile.district, 'Dhaka')
            self.assertEqual(profile.address, 'Demo road 1')

        urgent_request = BloodRequest.objects.get(requester__uap_id='20101002')
        self.assertEqual(urgent_request.needed_by, timezone.localdate())

    @override_settings(DEBUG=True)
    def test_seed_demo_does_not_add_requests_when_any_already_exist(self):
        requester = User.objects.create_user(
            'existing', 'existing@example.com', 'safe-test-password',
            full_name='Existing User', phone='01712345678',
        )
        existing_request = BloodRequest.objects.create(
            requester=requester,
            blood_group='O+',
            units=1,
            hospital='Existing Hospital',
            area='Uttara',
            needed_by=timezone.localdate(),
            contact_phone='01712345678',
        )

        call_command('seed_demo')

        self.assertEqual(list(BloodRequest.objects.all()), [existing_request])

    @override_settings(DEBUG=False)
    def test_seed_demo_refuses_when_debug_is_disabled(self):
        with self.assertRaisesMessage(
            CommandError,
            'Refusing to add demo data with DEBUG=False.',
        ):
            call_command('seed_demo')

        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(BloodRequest.objects.count(), 0)


