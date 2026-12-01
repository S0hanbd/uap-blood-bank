from datetime import date, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from donors.models import BloodRequest, Donation, DonorProfile, User


PASSWORD = 'demo-pass-482!'
DONATION_LOCATION = 'UAP Blood Bank Center'
FEMALE_DONOR_IDS = {'20101001', '20101003', '20101005', '20101007', '20101009'}

DONORS = (
    ('20101001', 'Nusrat Jahan', 'O+', 'Computer Science and Engineering (CSE)', 'Dhanmondi', None, False),
    ('20101002', 'Tanvir Hasan', 'A+', 'Electrical and Electronic Engineering (EEE)', 'Mirpur', 120, False),
    ('20101003', 'Farhana Akter', 'B+', 'Architecture', 'Green Road', 30, False),
    ('20101004', 'Rakib Chowdhury', 'O-', 'Civil Engineering (CE)', 'Uttara', 95, False),
    ('20101005', 'Sadia Islam', 'AB+', 'Pharmacy', 'Farmgate', None, False),
    ('20101006', 'Mahmudul Karim', 'B-', 'Business Administration', 'Mohammadpur', 60, False),
    ('20101007', 'Ayesha Siddiqua', 'A-', 'Law and Human Rights', 'Gulshan', None, False),
    ('20101008', 'Imran Hossain', 'O+', 'Computer Science and Engineering (CSE)', 'Banani', 10, False),
    ('20101009', 'Lamia Rahman', 'B+', 'English', 'Dhanmondi', 200, False),
    ('20101010', 'Hidden Donor', 'AB-', 'Pharmacy', 'Uttara', None, True),
)

REQUESTS = (
    (
        '20101002', 'B+', 2, 'Square Hospital', 'Dhanmondi', 0,
        '01710000001', 'Surgery at 4 pm. Ward 6, bed 12. Call before coming.',
    ),
    (
        '20101005', 'O-', 1, 'Dhaka Medical College Hospital', 'Farmgate', 3,
        '01710000004', '',
    ),
    (
        '20101001', 'A+', 3, 'BangabandhuSheikhMujibMedicalUniversityHospitalBlockD',
        'Dhanmondi', 10, '01710000000', '',
    ),
)


class Command(BaseCommand):
    help = 'Create the local demo donors and blood requests.'

    @staticmethod
    def update_user(uap_id, full_name, row_index):
        user, _ = User.objects.update_or_create(
            uap_id=uap_id,
            defaults={
                'full_name': full_name,
                'email': f'{uap_id}@example.com',
                'phone': f'0171{row_index:07d}',
                'email_verified': True,
            },
        )
        user.set_password(PASSWORD)
        user.save(update_fields=['password'])
        return user

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('Refusing to add demo data with DEBUG=False.')

        today = timezone.localdate()
        with transaction.atomic():
            users = {}
            for row_index, donor_data in enumerate(DONORS, start=1):
                uap_id, full_name, group, department, area, days, hidden = donor_data
                user = self.update_user(uap_id, full_name, row_index)
                users[uap_id] = user

                last_donation_date = today - timedelta(days=days) if days is not None else None
                profile, _ = DonorProfile.objects.update_or_create(
                    user=user,
                    defaults={
                        'blood_group': group,
                        'department': department,
                        'batch_name': 'Demo 2020',
                        'area': area,
                        'date_of_birth': date(2000, 1, 15),
                        'sex': 'female' if uap_id in FEMALE_DONOR_IDS else 'male',
                        'weight_kg': 60,
                        'district': 'Dhaka',
                        'address': 'Demo road 1',
                        'second_phone': '01810000001' if uap_id == '20101001' else '',
                        'recent_procedure': False,
                        'blood_infection': False,
                        'health_answered_on': today,
                        'last_donation_date': last_donation_date,
                        'is_hidden': hidden,
                    },
                )
                if last_donation_date is not None:
                    Donation.objects.update_or_create(
                        donor=profile,
                        date=last_donation_date,
                        defaults={'location': DONATION_LOCATION},
                    )

            self.update_user('20101011', 'No Profile Yet', 11)

            if not BloodRequest.objects.exists():
                for request_data in REQUESTS:
                    requester_id, group, units, hospital, area, days, phone, note = request_data
                    BloodRequest.objects.create(
                        requester=users[requester_id],
                        blood_group=group,
                        units=units,
                        hospital=hospital,
                        area=area,
                        needed_by=today + timedelta(days=days),
                        contact_phone=phone,
                        note=note,
                    )

        self.stdout.write(
            'Demo data ready. Log in with UAP ID 20101003 and password demo-pass-482!.'
        )