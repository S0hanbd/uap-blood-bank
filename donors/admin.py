from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import AdminUserCreationForm

from .forms import AdminLoginForm
from .models import BloodRequest, Confirmation, Donation, DonorProfile, Report, User

admin.site.login_form = AdminLoginForm


class DonorUserCreationForm(AdminUserCreationForm):
    class Meta(AdminUserCreationForm.Meta):
        model = User
        fields = ('uap_id', 'full_name', 'email', 'phone', 'email_verified')


class DonorUserAdmin(UserAdmin):
    add_form = DonorUserCreationForm
    fieldsets = UserAdmin.fieldsets + (
        ('Blood bank profile', {'fields': ('uap_id', 'full_name', 'phone', 'email_verified')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': (
                'uap_id',
                'full_name',
                'email',
                'phone',
                'email_verified',
                'usable_password',
                'password1',
                'password2',
            ),
        }),
    )
    list_display = ('uap_id', 'full_name', 'email', 'phone', 'is_active', 'email_verified', 'is_staff')
    list_filter = ('is_active', 'email_verified', 'is_staff')
    search_fields = ('uap_id', 'full_name', 'email', 'phone')
    ordering = ('uap_id',)
    actions = ('suspend_accounts', 'restore_accounts')

    def _set_active(self, request, queryset, active, verb):
        # Staff accounts are managed one by one, so a bulk action cannot lock moderators out.
        count = queryset.filter(is_staff=False, is_superuser=False).update(is_active=active)
        self.message_user(request, f'{verb} {count} account(s). Staff accounts are skipped.')

    @admin.action(description='Suspend selected accounts', permissions=['change'])
    def suspend_accounts(self, request, queryset):
        self._set_active(request, queryset, False, 'Suspended')

    @admin.action(description='Restore selected accounts', permissions=['change'])
    def restore_accounts(self, request, queryset):
        self._set_active(request, queryset, True, 'Restored')


admin.site.register(User, DonorUserAdmin)


@admin.register(DonorProfile)
class DonorProfileAdmin(admin.ModelAdmin):
    autocomplete_fields = ('user',)
    fields = (
        'user',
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
        'last_donation_date',
        'recent_procedure',
        'blood_infection',
        'health_answered_on',
        'is_hidden',
    )
    # Birth date, weight and health answers stay out of the list on purpose.
    list_display = (
        'full_name', 'uap_id', 'blood_group', 'area',
        'last_donation_date', 'is_hidden', 'account_active', 'email_confirmed',
    )
    list_filter = ('blood_group', 'area', 'district', 'is_hidden', 'user__is_active')
    search_fields = ('user__full_name', 'user__uap_id', 'user__phone', 'second_phone')
    list_select_related = ('user',)

    @admin.display(description='Name', ordering='user__full_name')
    def full_name(self, donor):
        return donor.user.full_name

    @admin.display(description='UAP ID', ordering='user__uap_id')
    def uap_id(self, donor):
        return donor.user.uap_id

    @admin.display(boolean=True, description='Account active')
    def account_active(self, donor):
        return donor.user.is_active

    @admin.display(boolean=True, description='Email confirmed')
    def email_confirmed(self, donor):
        return donor.user.email_verified


@admin.register(Donation)
class DonationAdmin(admin.ModelAdmin):
    autocomplete_fields = ('donor',)
    list_display = ('donor', 'date', 'location')
    search_fields = ('donor__user__full_name', 'donor__user__uap_id', 'location')
    list_select_related = ('donor__user',)


@admin.register(Confirmation)
class ConfirmationAdmin(admin.ModelAdmin):
    list_display = ('confirmer', 'donor', 'date')
    list_select_related = ('confirmer', 'donor__user')
    search_fields = ('confirmer__uap_id', 'donor__user__uap_id', 'donor__user__full_name')
    autocomplete_fields = ('confirmer', 'donor')


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    autocomplete_fields = ('reporter', 'donor', 'blood_request')
    list_display = ('__str__', 'reporter', 'created_at', 'resolved')
    list_filter = ('resolved',)
    search_fields = ('reason',)
    list_select_related = ('reporter', 'donor__user', 'blood_request')


@admin.register(BloodRequest)
class BloodRequestAdmin(admin.ModelAdmin):
    autocomplete_fields = ('requester',)
    list_select_related = ('requester',)
    list_display = ('blood_group', 'hospital', 'area', 'needed_by', 'status', 'requester')
    list_filter = ('status', 'blood_group', 'area')
    search_fields = ('hospital', 'requester__uap_id', 'requester__full_name')
