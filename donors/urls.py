from django.conf import settings
from django.urls import path
from django.views.generic import TemplateView

from . import views

legal = {'contact_email': settings.CONTACT_EMAIL}

urlpatterns = [
    path('', views.home, name='home'),
    path('search/', views.search, name='search'),
    path('donors/<int:donor_id>/confirm/', views.confirm, name='confirm'),
    path('register/', views.register, name='register'),
    path('confirm-email/resend/', views.confirm_email_resend, name='confirm_email_resend'),
    path('confirm-email/<str:token>/', views.confirm_email, name='confirm_email'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('account/', views.account, name='account'),
    path('account/delete/', views.delete_account, name='delete_account'),
    path('report/donor/<int:donor_id>/', views.report_donor, name='report_donor'),
    path('report/request/<int:request_id>/', views.report_request, name='report_request'),
    path('requests/', views.request_list, name='request_list'),
    path('requests/new/', views.request_create, name='request_create'),
    path('requests/<int:request_id>/', views.request_detail, name='request_detail'),
    path('requests/<int:request_id>/edit/', views.request_edit, name='request_edit'),
    path('requests/<int:request_id>/close/', views.request_close, name='request_close'),
    path('help/', TemplateView.as_view(template_name='pages/help.html'), name='help'),
    path('terms/', TemplateView.as_view(template_name='pages/terms.html', extra_context=legal), name='terms'),
    path('privacy/', TemplateView.as_view(template_name='pages/privacy.html', extra_context=legal), name='privacy'),
]