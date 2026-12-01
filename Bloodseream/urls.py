"""
URL configuration for Bloodseream project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.views import LoginView
from django.urls import include, path

from donors.forms import LoginForm, RateLimitedPasswordResetForm

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('donors.urls')),
    path(
        'password-reset/',
        auth_views.PasswordResetView.as_view(form_class=RateLimitedPasswordResetForm),
        name='password_reset_hyphen',
    ),
    path(
        'password_reset/',
        auth_views.PasswordResetView.as_view(form_class=RateLimitedPasswordResetForm),
        name='password_reset',
    ),
    path('login/', LoginView.as_view(authentication_form=LoginForm), name='login'),
    path(
        'password_change/',
        auth_views.PasswordChangeView.as_view(
            template_name='donors/password_change_form.html',
        ),
        name='password_change',
    ),
    path(
        'password_change/done/',
        auth_views.PasswordChangeDoneView.as_view(
            template_name='donors/password_change_done.html',
        ),
        name='password_change_done',
    ),
    path('', include('django.contrib.auth.urls')),
]
