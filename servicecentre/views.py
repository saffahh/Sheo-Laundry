
# Create your views here.
from django.shortcuts import render, redirect
from django.contrib import messages
from django.utils import timezone
from app.models import ServiceCentre_db

def sc_login(request):
    if request.session.get('sc_logged_in'):
        return redirect('sc_dashboard')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        try:
            sc = ServiceCentre_db.objects.get(username=username, is_active=True)
        except ServiceCentre_db.DoesNotExist:
            return render(request, 'service_centre/sc_login.html', {'error': True})

        if sc.password != password:
            return render(request, 'service_centre/sc_login.html', {'error': True})

        if sc.status != 'active':
            return render(request, 'service_centre/sc_login.html', {'inactive': True})

        request.session['sc_logged_in'] = True
        request.session['sc_id']        = sc.id
        request.session['sc_name']      = sc.service_centre_name or sc.service_centre_code
        request.session['sc_username']  = sc.username
        return redirect('sc_dashboard')

    return render(request, 'servicecentre/sc_login.html')


def sc_logout(request):
    for key in ['sc_logged_in', 'sc_id', 'sc_name', 'sc_username']:
        request.session.pop(key, None)
    return redirect('sc_login')