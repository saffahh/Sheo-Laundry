from django.urls import path
from . import views

urlpatterns = [
    path('', views.servicecentre_login, name='servicecentre_login'),
    path('dashboard/', views.servicecentre_dashboard, name='servicecentre_dashboard'),
    path('logout/', views.servicecentre_logout, name='servicecentre_logout'),
]