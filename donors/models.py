from datetime import timedelta

from django.conf import settings
from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import IntegrityError, models, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, uap_id, email, password, **extra_fields):
        if not uap_id:
            raise ValueError('The UAP ID must be set.')
        if not email:
            raise ValueError('The email address must be set.')
        email = self.normalize_email(email)
        extra_fields['username'] = uap_id
        user = self.model(uap_id=uap_id, email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, uap_id, email=None, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        return self._create_user(uap_id, email, password, **extra_fields)

    def create_superuser(self, uap_id, email=None, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields['email_verified'] = True
        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')
        return self._create_user(uap_id, email, password, **extra_fields)


BLOOD_GROUP_CHOICES = [
    ('A+', 'A+'),
    ('A-', 'A-'),
    ('B+', 'B+'),
    ('B-', 'B-'),
    ('AB+', 'AB+'),
    ('AB-', 'AB-'),
    ('O+', 'O+'),
    ('O-', 'O-'),
]

DEPARTMENT_CHOICES = [
    ('School of Engineering', [
        ('Computer Science and Engineering (CSE)', 'Computer Science and Engineering (CSE)'),
        ('Civil Engineering (CE)', 'Civil Engineering (CE)'),
        ('Electrical and Electronic Engineering (EEE)', 'Electrical and Electronic Engineering (EEE)'),
    ]),
    ('School of Environmental Science and Design', [
        ('Architecture', 'Architecture'),
    ]),
    ('School of Business', [
        ('Business Administration', 'Business Administration'),
    ]),
    ('School of Humanities and Social Science', [
        ('English', 'English'),
    ]),
    ('School of Law', [
        ('Law and Human Rights', 'Law and Human Rights'),
    ]),
    ('School of Medicine', [
        ('Pharmacy', 'Pharmacy'),
    ]),
]

DISTRICT_CHOICES = (
    ('Bagerhat', 'Bagerhat'),
    ('Bandarban', 'Bandarban'),
    ('Barguna', 'Barguna'),
    ('Barishal', 'Barishal'),
    ('Bhola', 'Bhola'),
    ('Bogura', 'Bogura'),
    ('Brahmanbaria', 'Brahmanbaria'),
    ('Chandpur', 'Chandpur'),
    ('Chapainawabganj', 'Chapainawabganj'),
    ('Chattogram', 'Chattogram'),
    ('Chuadanga', 'Chuadanga'),
    ("Cox's Bazar", "Cox's Bazar"),
    ('Cumilla', 'Cumilla'),
    ('Dhaka', 'Dhaka'),
    ('Dinajpur', 'Dinajpur'),
    ('Faridpur', 'Faridpur'),
    ('Feni', 'Feni'),
    ('Gaibandha', 'Gaibandha'),
    ('Gazipur', 'Gazipur'),
    ('Gopalganj', 'Gopalganj'),
    ('Habiganj', 'Habiganj'),
    ('Jamalpur', 'Jamalpur'),
    ('Jashore', 'Jashore'),
    ('Jhalokati', 'Jhalokati'),
    ('Jhenaidah', 'Jhenaidah'),
    ('Joypurhat', 'Joypurhat'),
    ('Khagrachhari', 'Khagrachhari'),
    ('Khulna', 'Khulna'),
    ('Kishoreganj', 'Kishoreganj'),
    ('Kurigram', 'Kurigram'),
    ('Kushtia', 'Kushtia'),
    ('Lakshmipur', 'Lakshmipur'),
    ('Lalmonirhat', 'Lalmonirhat'),
    ('Madaripur', 'Madaripur'),
    ('Magura', 'Magura'),
    ('Manikganj', 'Manikganj'),
    ('Meherpur', 'Meherpur'),
    ('Moulvibazar', 'Moulvibazar'),
    ('Munshiganj', 'Munshiganj'),
    ('Mymensingh', 'Mymensingh'),
    ('Naogaon', 'Naogaon'),
    ('Narail', 'Narail'),
    ('Narayanganj', 'Narayanganj'),
    ('Narsingdi', 'Narsingdi'),
    ('Natore', 'Natore'),
    ('Netrokona', 'Netrokona'),
    ('Nilphamari', 'Nilphamari'),
    ('Noakhali', 'Noakhali'),
    ('Pabna', 'Pabna'),
    ('Panchagarh', 'Panchagarh'),
    ('Patuakhali', 'Patuakhali'),
    ('Pirojpur', 'Pirojpur'),
    ('Rajbari', 'Rajbari'),
    ('Rajshahi', 'Rajshahi'),
    ('Rangamati', 'Rangamati'),
    ('Rangpur', 'Rangpur'),
    ('Satkhira', 'Satkhira'),
    ('Shariatpur', 'Shariatpur'),
    ('Sherpur', 'Sherpur'),
    ('Sirajganj', 'Sirajganj'),
    ('Sunamganj', 'Sunamganj'),
    ('Sylhet', 'Sylhet'),
    ('Tangail', 'Tangail'),
    ('Thakurgaon', 'Thakurgaon'),
)

PHONE_VALIDATORS = (
    RegexValidator(
        regex=r'\A(?:(?:\+?880|0)?1[3-9]\d{8}|\+[1-9]\d{7,14})\Z',
        message=_('Enter a valid Bangladeshi or E.164 phone number.'),
    ),
)

# Red-cell compatibility: recipient group -> donor groups they can receive from.
COMPATIBLE_DONORS = {
    'O-': ['O-'],
    'O+': ['O+', 'O-'],
    'A-': ['A-', 'O-'],
    'A+': ['A+', 'A-', 'O+', 'O-'],
    'B-': ['B-', 'O-'],
    'B+': ['B+', 'B-', 'O+', 'O-'],
    'AB-': ['AB-', 'A-', 'B-', 'O-'],
    'AB+': ['AB+', 'AB-', 'A+', 'A-', 'B+', 'B-', 'O+', 'O-'],
}


def can_donate_to(donor_group):
    """Recipient groups a donor of `donor_group` can give red cells to."""
    return [recipient for recipient, donors in COMPATIBLE_DONORS.items() if donor_group in donors]


def years_ago(today, years):
    try:
        return today.replace(year=today.year - years)
    except ValueError:
        return today.replace(year=today.year - years, day=28)


def rested_condition(today):
    return (
        Q(last_donation_date__isnull=True)
        | Q(sex='male', last_donation_date__lte=today - timedelta(days=90))
        | Q(sex='female', last_donation_date__lte=today - timedelta(days=120))
    )


class User(AbstractUser):
    uap_id = models.CharField(
        _('UAP ID'),
        max_length=17,
        unique=True,
    )
    full_name = models.CharField(_('full name'), max_length=150)
    email = models.EmailField(_('email address'), unique=True)
    email_verified = models.BooleanField(default=False)
    phone = models.CharField(
        _('phone number'),
        max_length=16,
        validators=PHONE_VALIDATORS,
    )

    USERNAME_FIELD = 'uap_id'
    REQUIRED_FIELDS = ['full_name', 'email', 'phone']
    objects = UserManager()

    def __str__(self):
        return self.uap_id

    @property
    def can_see_contacts(self):
        return self.is_active and self.email_verified

    @property
    def whatsapp_number(self):
        """Digits for a wa.me link; local Bangladeshi numbers get the 880 country code."""
        digits = ''.join(ch for ch in self.phone if ch.isdigit())
        if digits.startswith('0'):
            return '88' + digits
        if digits.startswith('1') and len(digits) == 10:
            return '880' + digits
        return digits

    def save(self, *args, **kwargs):
        self.username = self.uap_id
        super().save(*args, **kwargs)


class DonorProfileQuerySet(models.QuerySet):
    def listed(self):
        return self.filter(
            is_hidden=False,
            user__is_active=True,
            user__email_verified=True,
        ).fit()

    def fit(self):
        today = timezone.localdate()
        return self.filter(
            date_of_birth__lte=years_ago(today, 18),
            date_of_birth__gt=years_ago(today, 61),
            sex__in=('male', 'female'),
            weight_kg__gte=50,
            district__gt='',
            address__gt='',
            health_answered_on__isnull=False,
            recent_procedure=False,
            blood_infection=False,
        )

    def rested(self):
        return self.filter(rested_condition(timezone.localdate()))


class DonorProfile(models.Model):
    BLOOD_GROUP_CHOICES = BLOOD_GROUP_CHOICES
    DISTRICT_CHOICES = DISTRICT_CHOICES
    SEX_CHOICES = [
        ('male', 'Male'),
        ('female', 'Female'),
    ]
    AREA_CHOICES = [
        ('Badda', 'Badda'),
        ('Banani', 'Banani'),
        ('Bashundhara', 'Bashundhara'),
        ('Dhanmondi', 'Dhanmondi'),
        ('Farmgate', 'Farmgate'),
        ('Green Road', 'Green Road'),
        ('Gulshan', 'Gulshan'),
        ('Jatrabari', 'Jatrabari'),
        ('Mirpur', 'Mirpur'),
        ('Mogbazar', 'Mogbazar'),
        ('Mohakhali', 'Mohakhali'),
        ('Mohammadpur', 'Mohammadpur'),
        ('Motijheel', 'Motijheel'),
        ('Old Dhaka', 'Old Dhaka'),
        ('Panthapath', 'Panthapath'),
        ('Savar', 'Savar'),
        ('Shahbag', 'Shahbag'),
        ('Tejgaon', 'Tejgaon'),
        ('Uttara', 'Uttara'),
        ('Other', 'Other'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='donor_profile',
    )
    blood_group = models.CharField(max_length=3, choices=BLOOD_GROUP_CHOICES)
    department = models.CharField(max_length=100, choices=DEPARTMENT_CHOICES)
    batch_name = models.CharField(max_length=100)
    area = models.CharField(max_length=20, choices=AREA_CHOICES)
    date_of_birth = models.DateField(_('date of birth'), blank=True, null=True)
    sex = models.CharField(max_length=6, choices=SEX_CHOICES, blank=True, default='')
    weight_kg = models.PositiveSmallIntegerField(
        _('Body weight (kg)'),
        blank=True,
        null=True,
        validators=[MinValueValidator(30), MaxValueValidator(200)],
    )
    district = models.CharField(
        _('district'),
        max_length=20,
        choices=DISTRICT_CHOICES,
        blank=True,
        default='',
    )
    address = models.CharField(
        _('Road, house or neighbourhood'),
        max_length=200,
        blank=True,
        default='',
    )
    second_phone = models.CharField(
        _('second phone number'),
        max_length=16,
        blank=True,
        default='',
        validators=PHONE_VALIDATORS,
    )
    recent_procedure = models.BooleanField(default=False)
    blood_infection = models.BooleanField(default=False)
    health_answered_on = models.DateField(blank=True, null=True)
    last_donation_date = models.DateField(blank=True, null=True)
    is_hidden = models.BooleanField(default=False)
    objects = DonorProfileQuerySet.as_manager()

    @property
    def next_eligible_date(self):
        if self.last_donation_date is None:
            return None
        return self.last_donation_date + timedelta(days=self.rest_days)

    @property
    def rest_days(self):
        return 120 if self.sex == 'female' else 90

    @property
    def is_rested(self):
        next_eligible_date = self.next_eligible_date
        return next_eligible_date is None or timezone.localdate() >= next_eligible_date

    @property
    def is_eligible(self):
        return self.is_rested and self.is_fit

    @property
    def days_until_eligible(self):
        if self.is_rested:
            return 0
        return (self.next_eligible_date - timezone.localdate()).days

    @property
    def cooldown_percent(self):
        """How far through the rest period the donor is, 0-100."""
        return min(100, max(0, round((self.rest_days - self.days_until_eligible) * 100 / self.rest_days)))

    def profile_problems(self):
        problems = []
        if (
            self.date_of_birth is None
            or not self.sex
            or self.weight_kg is None
            or not self.district
            or not self.address.strip()
        ):
            problems.append('Complete your donor details.')

        if self.date_of_birth is not None:
            today = timezone.localdate()
            if (
                self.date_of_birth > years_ago(today, 18)
                or self.date_of_birth <= years_ago(today, 61)
            ):
                problems.append('You must be 18 to 60 years old.')

        if self.weight_kg is not None and self.weight_kg < 50:
            problems.append('Your weight must be at least 50 kg.')

        if self.health_answered_on is None:
            problems.append('Answer the health questions.')
        if self.recent_procedure:
            problems.append('Wait after a recent tattoo, piercing or surgery.')
        if self.blood_infection:
            problems.append('A past hepatitis B, hepatitis C or HIV infection means you cannot donate.')

        return problems

    @property
    def is_fit(self):
        return not self.profile_problems()

    def __str__(self):
        return f'{self.user.full_name} ({self.blood_group})'


class Donation(models.Model):
    donor = models.ForeignKey(
        DonorProfile,
        on_delete=models.CASCADE,
        related_name='donations',
    )
    date = models.DateField(default=timezone.localdate)
    location = models.CharField(max_length=255, default='UAP Blood Bank Center')

    def __str__(self):
        return f'{self.donor} - {self.date}'


class Confirmation(models.Model):
    confirmer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='confirmations',
    )
    donor = models.ForeignKey(
        DonorProfile,
        on_delete=models.CASCADE,
        related_name='confirmations',
    )
    date = models.DateField(default=timezone.localdate)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('confirmer', 'donor', 'date'),
                name='unique_daily_confirmation',
            ),
        ]

    def __str__(self):
        return f'{self.confirmer} confirmed {self.donor} on {self.date}'


class BloodRequestQuerySet(models.QuerySet):
    def active(self):
        return self.filter(
            status=BloodRequest.OPEN,
            needed_by__gte=timezone.localdate(),
            requester__is_active=True,
            requester__email_verified=True,
        )


class BloodRequest(models.Model):
    OPEN = 'open'
    FULFILLED = 'fulfilled'
    CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (OPEN, 'Open'),
        (FULFILLED, 'Fulfilled'),
        (CANCELLED, 'Cancelled'),
    ]
    WHOLE = 'whole'
    COMPONENT_CHOICES = [
        (WHOLE, 'Whole blood or red cells'),
        ('platelets', 'Platelets'),
        ('plasma', 'Plasma'),
    ]

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='blood_requests',
    )
    blood_group = models.CharField(_('patient blood group'), max_length=3, choices=BLOOD_GROUP_CHOICES)
    component = models.CharField(_('blood component'), max_length=10, choices=COMPONENT_CHOICES, default=WHOLE)
    units = models.PositiveSmallIntegerField(
        _('bags needed'),
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    hospital = models.CharField(_('hospital'), max_length=150)
    area = models.CharField(_('area'), max_length=20, choices=DonorProfile.AREA_CHOICES)
    needed_by = models.DateField(_('needed by'))
    needed_time = models.TimeField(_('needed time'), blank=True, null=True)
    contact_phone = models.CharField(
        _('contact phone'),
        max_length=16,
        validators=User._meta.get_field('phone').validators,
    )
    note = models.TextField(_('details'), max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=OPEN)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = BloodRequestQuerySet.as_manager()

    class Meta:
        ordering = ['needed_by', models.F('needed_time').asc(nulls_last=True), '-created_at']
        indexes = [models.Index(fields=['status', 'needed_by'], name='request_status_date_idx')]

    def __str__(self):
        return f'{self.blood_group} at {self.hospital} by {self.needed_by}'

    @property
    def is_active(self):
        return self.status == self.OPEN and self.needed_by >= timezone.localdate()

    @property
    def is_urgent(self):
        return self.is_active and self.needed_by <= timezone.localdate() + timedelta(days=1)

    @property
    def summary(self):
        """Shareable text: never a name, phone number or note."""
        return (
            f'{self.blood_group} {self.get_component_display().lower()} needed: {self.units} bag(s) '
            f'at {self.hospital}, by {date_format(self.needed_by, "M j, Y")}.'
        )

    @property
    def compatible_groups(self):
        return COMPATIBLE_DONORS[self.blood_group]


class Report(models.Model):
    # The report stays, without a name, if the reporter leaves; it goes with its target.
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='reports',
    )
    donor = models.ForeignKey(
        DonorProfile,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='reports',
    )
    blood_request = models.ForeignKey(
        BloodRequest,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='reports',
    )
    reason = models.CharField(_('reason'), max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ['resolved', '-created_at']
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(donor__isnull=False, blood_request__isnull=True)
                    | Q(donor__isnull=True, blood_request__isnull=False)
                ),
                name='report_exactly_one_target',
            ),
        ]

    def __str__(self):
        return f'Report #{self.pk} about {self.donor or self.blood_request}'


def lock_user(user):
    """Inside a transaction: make this member's other requests wait until it ends."""
    User.objects.select_for_update().get(pk=user.pk)


def create_confirmation(confirmer, donor):
    confirmation_date = timezone.localdate()

    try:
        with transaction.atomic():
            lock_user(confirmer)

            if donor.user_id == confirmer.pk:
                raise ValidationError('You cannot confirm yourself.')

            confirmations = Confirmation.objects.filter(
                confirmer=confirmer,
                date=confirmation_date,
            )
            if confirmations.filter(donor=donor).exists():
                raise ValidationError('You have already confirmed this donor today.')
            if confirmations.count() >= 2:
                raise ValidationError('You can confirm at most two donors per day.')

            return Confirmation.objects.create(
                confirmer=confirmer,
                donor=donor,
                date=confirmation_date,
            )
    except IntegrityError as error:
        if Confirmation.objects.filter(
            confirmer=confirmer,
            donor=donor,
            date=confirmation_date,
        ).exists():
            raise ValidationError('You have already confirmed this donor today.') from error
        raise
