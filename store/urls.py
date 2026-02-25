from django.urls import path
from . import views

urlpatterns = [
    path('', views.store_login, name='store_login'),
    path('logout/', views.store_logout, name='store_logout'),
    path('home/', views.store_home, name='store_home'),
   
]