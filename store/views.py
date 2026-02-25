from django.shortcuts import render, redirect
from django.contrib import messages
from app.models import *


def store_login(request):
    if request.session.get('store_id'):
        return redirect('store_home')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        remember_me = request.POST.get('remember_me')

        try:
            store = Store_db.objects.get(username=username, is_active=True)
        except Store_db.DoesNotExist:
            return render(request, 'store/store_login.html', {'error': 'Invalid username or password.'})

        # Plain text comparison — matches how admin creates stores
        if store.password != password:
            return render(request, 'store/store_login.html', {'error': 'Invalid username or password.'})

        if store.status == 'inactive':
            return render(request, 'store/store_login.html', {'error': 'Your account is inactive. Contact support.'})

        # Set session
        request.session['store_id'] = store.id
        request.session['store_username'] = store.username
        request.session['store_name'] = store.store_name
        request.session['store_code'] = store.store_code
        request.session['owner_name'] = store.owner_full_name  # used in navbar

        if remember_me:
            request.session.set_expiry(60 * 60 * 24 * 30)  # 30 days
        else:
            request.session.set_expiry(0)  # closes with browser

        return redirect('store_home')

    return render(request, 'store/store_login.html')
def store_logout(request):
    request.session.flush()
    messages.success(request, 'You have been logged out.')
    return redirect('store_login')


def store_home(request):
    # Replace these with real querysets once you have Order/Customer models
    context = {
        'total_orders': 0,
        'pending_orders': 0,
        'total_customers': 0,
        'total_revenue': '0.00',
        'recent_orders': [],  # Replace with Order.objects.filter(store=...).order_by('-date')[:5]
    }
    return render(request, 'store/store_home.html', context)

# Create your views here.
