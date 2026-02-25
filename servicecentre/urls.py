from django.urls import path
from . import views

urlpatterns = [
   path('',  views.sc_login,  name='sc_login'),
    path('logout/', views.sc_logout, name='sc_logout'),
]