from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserCreationForm

from .forms import AdminLoginForm
from .models import BloodRequest, Confirmation, Donation, DonorProfile, Report, User

admin.site.login_form = AdminLoginForm


class DonorUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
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
    list_display = ('uap_id', 'full_name', 'email', 'email_verified', 'is_staff')
    search_fields = ('uap_id', 'full_name', 'email')
    ordering = ('uap_id',)


admin.site.register(User, DonorUserAdmin)


@admin.register(DonorProfile)
class DonorProfileAdmin(admin.ModelAdmin):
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
        'last_donation_date',
        'recent_illness',
        'recent_procedure',
        'pregnant_or_breastfeeding',
        'blood_infection',
        'health_answered_on',
        'is_hidden',
    )
    list_display = ('user', 'blood_group', 'area', 'last_donation_date', 'is_hidden')


admin.site.register(Donation)
admin.site.register(Confirmation)


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'reporter', 'created_at', 'resolved')
    list_filter = ('resolved',)
    search_fields = ('reason',)
    list_select_related = ('reporter', 'donor__user', 'blood_request')


@admin.register(BloodRequest)
class BloodRequestAdmin(admin.ModelAdmin):
    list_display = ('blood_group', 'hospital', 'area', 'needed_by', 'status', 'requester')
    list_filter = ('status', 'blood_group', 'area')
    search_fields = ('hospital', 'requester__uap_id', 'requester__full_name')
