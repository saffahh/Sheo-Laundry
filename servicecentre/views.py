
# Create your views here.
from django.shortcuts import render, redirect
from django.contrib import messages
from django.utils import timezone
from app.models import ServiceCentre_db


def servicecentre_login(request):
    if request.method == "POST":
        username = request.POST.get("username")
        password = request.POST.get("password")

        try:
            servicecentre = ServiceCentre_db.objects.get(
                username=username,
                password=password,
                status="active",
                is_active=True
            )

            # Save session
            request.session['servicecentre_id'] = servicecentre.id
            request.session['servicecentre_name'] = servicecentre.service_centre_name

            # Update last login
            servicecentre.last_login = timezone.now()
            servicecentre.save()

            return redirect('servicecentre_dashboard')

        except ServiceCentre_db.DoesNotExist:
            messages.error(request, "Invalid Username or Password")

    return render(request, "servicecentre/sc_login.html")

def servicecentre_dashboard(request):
    servicecentre_id = request.session.get('servicecentre_id')

    if not servicecentre_id:
        return redirect('servicecentre_login')

    servicecentre = ServiceCentre_db.objects.get(id=servicecentre_id)

    context = {
        "servicecentre": servicecentre
    }

    return render(request, "servicecentre/sc_dashboard.html", context)

def servicecentre_logout(request):
    request.session.flush()
    return redirect('servicecentre_login')

# Create your views here.
