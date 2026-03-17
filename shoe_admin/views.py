import random
import string
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from app.models import *
from .utils import generate_manager_id, generate_centre_code, generate_username, generate_password
import uuid
import io
import zipfile
from django.http import HttpResponse
from django.conf import settings
from django.db.models import Sum, Count
from decimal import Decimal
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.shortcuts import render
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal
from django.views.decorators.http import require_POST
from django.http import JsonResponse

def home(request):
    from django.db.models import Sum, Count
    from django.utils import timezone
    from datetime import timedelta
    import json

    today     = timezone.now().date()
    week_ago  = today - timedelta(days=6)

    all_orders = ServiceOrder_db.objects.all()

    # ── KPI Cards ─────────────────────────────────────────────────────────
    total_orders    = all_orders.count()
    weekly_orders   = all_orders.filter(created_at__date__gte=week_ago).count()
    pending_orders  = all_orders.filter(order_status='Pending').count()
    total_customers = Customer_db.objects.count()

    # ── Today Stats ───────────────────────────────────────────────────────
    today_orders   = all_orders.filter(created_at__date=today)
    revenue_today  = today_orders.filter(payment_status='Paid').aggregate(t=Sum('total_amount'))['t'] or 0
    delivered_today = today_orders.filter(order_status='Delivered').count()
    new_orders_today = today_orders.count()
    unpaid_orders  = all_orders.filter(payment_status='Pending').count()

    # ── 7-day chart data ──────────────────────────────────────────────────
    day_labels      = []
    delivered_data  = []
    pending_data    = []
    cancelled_data  = []
    revenue_data    = []

    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        day_qs = all_orders.filter(created_at__date=d)
        day_labels.append(d.strftime('%d %b'))
        delivered_data.append(day_qs.filter(order_status='Delivered').count())
        pending_data.append(day_qs.filter(order_status='Pending').count())
        cancelled_data.append(day_qs.filter(order_status='Cancelled').count())
        rev = day_qs.filter(payment_status='Paid').aggregate(t=Sum('total_amount'))['t'] or 0
        revenue_data.append(float(rev))

    # ── Donut totals ──────────────────────────────────────────────────────
    delivered_total  = all_orders.filter(order_status='Delivered').count()
    pending_total    = all_orders.filter(order_status='Pending').count()
    processing_total = all_orders.filter(order_status='Processing').count()
    cancelled_total  = all_orders.filter(order_status='Cancelled').count()

    # ── Top Stores ────────────────────────────────────────────────────────
    top_stores = (
        Store_db.objects
        .annotate(
            order_count   = Count('orders'),
            total_revenue = Sum('orders__total_amount'),
        )
        .order_by('-total_revenue')[:5]
    )

    # ── Top Customers ─────────────────────────────────────────────────────
    top_customers = (
        Customer_db.objects
        .annotate(
            order_count = Count('orders'),
            total_spent = Sum('orders__total_amount'),
        )
        .order_by('-total_spent')[:5]
    )

    # ── Recent Orders ─────────────────────────────────────────────────────
    recent_orders = (
        all_orders
        .select_related('customer', 'store')
        .order_by('-created_at')[:5]
    )

    return render(request, 'admin/admin_home.html', {
        # KPI
        'total_orders':     total_orders,
        'weekly_orders':    weekly_orders,
        'pending_orders':   pending_orders,
        'total_customers':  total_customers,
        # Today
        'revenue_today':    revenue_today,
        'delivered_today':  delivered_today,
        'new_orders_today': new_orders_today,
        'unpaid_orders':    unpaid_orders,
        # Charts
        'day_labels':       json.dumps(day_labels),
        'delivered_data':   json.dumps(delivered_data),
        'pending_data':     json.dumps(pending_data),
        'cancelled_data':   json.dumps(cancelled_data),
        'revenue_data':     json.dumps(revenue_data),
        # Donut
        'delivered_total':  delivered_total,
        'pending_total':    pending_total,
        'processing_total': processing_total,
        'cancelled_total':  cancelled_total,
        # Lists
        'top_stores':       top_stores,
        'top_customers':    top_customers,
        'recent_orders':    recent_orders,
    })

# ─────────────────────────────────────────────
# MANAGERS
# ─────────────────────────────────────────────
def managers_list(request):
    managers = Managers_db.objects.filter(is_active=True).order_by('-created_at')
    return render(request, 'admin/admin_managers.html', {'managers': managers})


def add_manager(request):
    if request.method == 'POST':
        full_name     = request.POST.get('full_name', '').strip()
        email         = request.POST.get('email', '').strip()
        phone         = request.POST.get('phone', '').strip()
        date_of_birth = request.POST.get('date_of_birth') or None
        address       = request.POST.get('address', '').strip()
        permissions   = ', '.join(request.POST.getlist('permissions'))

        if not full_name or not email or not phone:
            messages.error(request, 'Name, email and phone are required.')
            return redirect('managers_list')

        if Managers_db.objects.filter(email=email).exists():
            messages.error(request, 'A manager with this email already exists.')
            return redirect('managers_list')

        username = generate_username(full_name)
        password = generate_password()

        while Managers_db.objects.filter(username=username).exists():
            username = generate_username(full_name)

        Managers_db.objects.create(
            manager_id    = generate_manager_id(),
            username      = username,
            password      = password,
            full_name     = full_name,
            email         = email,
            phone         = phone,
            date_of_birth = date_of_birth,
            address       = address,
            permissions   = permissions,
        )

        messages.success(request, f'Manager "{full_name}" created successfully.')
        return redirect('managers_list')

    return redirect('managers_list')


def update_manager(request, manager_id):
    manager = get_object_or_404(Managers_db, id=manager_id)

    if request.method == 'POST':
        full_name     = request.POST.get('full_name', '').strip()
        email         = request.POST.get('email', '').strip()
        phone         = request.POST.get('phone', '').strip()
        address       = request.POST.get('address', '').strip()
        date_of_birth = request.POST.get('date_of_birth') or None
        permissions   = ', '.join(request.POST.getlist('permissions'))

        if not full_name or not email:
            messages.error(request, 'Name and email are required.')
            return redirect('managers_list')

        if Managers_db.objects.filter(email=email).exclude(id=manager_id).exists():
            messages.error(request, 'Another manager already uses this email.')
            return redirect('managers_list')

        manager.full_name     = full_name
        manager.email         = email
        manager.phone         = phone
        manager.address       = address
        manager.date_of_birth = date_of_birth
        manager.permissions   = permissions
        manager.save()

        messages.success(request, f'Manager "{full_name}" updated successfully.')
        return redirect('managers_list')

    return redirect('managers_list')


def delete_manager(request, manager_id):
    manager = get_object_or_404(Managers_db, id=manager_id)
    manager.is_active = False
    manager.status    = 'inactive'
    manager.save()
    messages.success(request, f'Manager "{manager.full_name}" has been removed.')
    return redirect('managers_list')


# ─────────────────────────────────────────────
# SERVICE CENTRES
# ─────────────────────────────────────────────
def service_centres_list(request):
    service_centres = ServiceCentre_db.objects.filter(is_active=True).order_by('-created_at')
    return render(request, 'admin/admin_service_center.html', {'service_centres': service_centres})


def generate_sc_username():
    last = ServiceCentre_db.objects.order_by('-id').first()
    if last:
        try:
            num = int(last.username.replace('SC', '')) + 1
        except ValueError:
            num = ServiceCentre_db.objects.count() + 1
    else:
        num = 1
    return f"SC{str(num).zfill(3)}"


def add_service_centre(request):
    if request.method == 'POST':
        operator_full_name  = request.POST.get('operator_full_name', '').strip()
        operator_email      = request.POST.get('operator_email', '').strip()
        operator_phone      = request.POST.get('operator_phone', '').strip()
        service_centre_name = request.POST.get('service_centre_name', '').strip()
        location            = request.POST.get('location', '').strip()
        address             = request.POST.get('address', '').strip()
        pincode             = request.POST.get('pincode', '').strip() 

        if not all([operator_full_name, operator_email, operator_phone, service_centre_name, location]):
            messages.error(request, 'All required fields must be filled.')
            return redirect('service_centres_list')

        if ServiceCentre_db.objects.filter(operator_email=operator_email).exists():
            messages.error(request, 'A service centre with this email already exists.')
            return redirect('service_centres_list')

        username = generate_sc_username()
        password = generate_password()

        ServiceCentre_db.objects.create(
            service_centre_code = generate_centre_code(),
            username            = username,
            password            = password,
            operator_full_name  = operator_full_name,
            operator_email      = operator_email,
            operator_phone      = operator_phone,
            service_centre_name = service_centre_name,
            location            = location,
            address             = address,
            pincode             = pincode,
        )

        messages.success(request, f'Service centre created successfully. Username: {username}')
        return redirect('service_centres_list')

    return redirect('service_centres_list')


def update_service_centre(request, centre_id):
    centre = get_object_or_404(ServiceCentre_db, id=centre_id)

    if request.method == 'POST':
        operator_full_name  = request.POST.get('operator_full_name', '').strip()
        operator_email      = request.POST.get('operator_email', '').strip()
        operator_phone      = request.POST.get('operator_phone', '').strip()
        service_centre_name = request.POST.get('service_centre_name', '').strip()
        location            = request.POST.get('location', '').strip()
        address             = request.POST.get('address', '').strip()
        pincode = request.POST.get('pincode', '').strip()
        status              = request.POST.get('status', 'active')

        if not all([operator_full_name, operator_email, operator_phone, service_centre_name, location]):
            messages.error(request, 'All required fields must be filled.')
            # ── Stay on detail page even on validation error ──
            return redirect('admin_view_service_centre', centre_id=centre_id)

        if ServiceCentre_db.objects.filter(operator_email=operator_email).exclude(id=centre_id).exists():
            messages.error(request, 'Another service centre already uses this email.')
            return redirect('admin_view_service_centre', centre_id=centre_id)

        centre.operator_full_name  = operator_full_name
        centre.operator_email      = operator_email
        centre.operator_phone      = operator_phone
        centre.service_centre_name = service_centre_name
        centre.pincode             = pincode
        centre.location            = location
        centre.address             = address
        centre.status              = status
        centre.save()

        messages.success(request, 'Service centre updated successfully.')
        # ── Redirect back to the DETAIL page, not the list ──
        return redirect('admin_view_service_centre', centre_id=centre_id)

    return redirect('admin_view_service_centre', centre_id=centre_id)


def delete_service_centre(request, centre_id):
    centre = get_object_or_404(ServiceCentre_db, id=centre_id)
    centre.is_active = False
    centre.status    = 'inactive'
    centre.save()
    messages.success(request, f'Service centre "{centre.service_centre_name}" has been removed.')
    return redirect('service_centres_list')


# ─────────────────────────────────────────────
# CATEGORIES
# ─────────────────────────────────────────────
def categories_list(request):
    categories = Category_db.objects.all().order_by('-created_on')
    return render(request, 'admin/admin_categories.html', {'categories': categories})


def add_category(request):
    if request.method == 'POST':
        category_name = request.POST.get('category_name', '').strip()
        status        = request.POST.get('status', 'active').strip()

        if not category_name:
            messages.error(request, 'Category name is required.')
            return redirect('categories_list')

        if Category_db.objects.filter(category_name__iexact=category_name).exists():
            messages.error(request, 'A category with this name already exists.')
            return redirect('categories_list')

        # ── Auto-generate category code from name ──────────────────────────
        # e.g. "Dry Cleaning" → "DRY-CLN", then append number if clash
        import re
        words = re.sub(r'[^a-zA-Z0-9 ]', '', category_name).upper().split()
        if len(words) == 1:
            base_code = words[0][:6]           # "CLEANING" → "CLEANI"
        else:
            base_code = ''.join(w[:3] for w in words[:3])  # "DRY CLN" → "DRYCLН"

        base_code = base_code[:8]  # cap at 8 chars

        # Ensure uniqueness by appending a counter if needed
        category_code = base_code
        counter = 1
        while Category_db.objects.filter(category_code__iexact=category_code).exists():
            category_code = f"{base_code}{counter}"
            counter += 1

        Category_db.objects.create(
            category_name=category_name,
            category_code=category_code,
            status=status,
        )

        messages.success(request, f'Category "{category_name}" created. Code: {category_code}')
        return redirect('categories_list')

    return redirect('categories_list')


def update_category(request, category_id):
    category = get_object_or_404(Category_db, id=category_id)

    if request.method == 'POST':
        category_name = request.POST.get('category_name', '').strip()
        status        = request.POST.get('status', 'active')

        if not category_name:
            messages.error(request, 'Category name is required.')
            return redirect('categories_list')

        if Category_db.objects.filter(category_name__iexact=category_name).exclude(id=category_id).exists():
            messages.error(request, 'Another category with this name already exists.')
            return redirect('categories_list')

        category.category_name = category_name
        category.status        = status
        category.save()

        messages.success(request, 'Category updated successfully.')
        return redirect('categories_list')

    return redirect('categories_list')


def delete_category(request, category_id):
    category = get_object_or_404(Category_db, id=category_id)
    category.delete()
    messages.success(request, f'Category "{category.category_name}" has been deleted.')
    return redirect('categories_list')


# ─────────────────────────────────────────────
# SERVICES
# ─────────────────────────────────────────────
def services_list(request):
    services   = Service_db.objects.select_related('category').order_by('-created_at')
    categories = Category_db.objects.filter(status='active')
    return render(request, 'admin/admin_create_services.html', {'services': services, 'categories': categories})


def add_service(request):
    if request.method == 'POST':
        service_name        = request.POST.get('service_name', '').strip()
        category_id         = request.POST.get('category', '').strip()
        service_price       = request.POST.get('service_price', '').strip()
        estimated_time      = request.POST.get('estimated_time', '').strip()
        service_description = request.POST.get('service_description', '').strip()

        if not all([service_name, category_id, service_price, estimated_time, service_description]):
            messages.error(request, 'All fields are required.')
            return redirect('services_list')

        category = get_object_or_404(Category_db, id=category_id)

        if Service_db.objects.filter(service_name=service_name, category=category).exists():
            messages.error(request, 'This service already exists under the selected category.')
            return redirect('services_list')

        Service_db.objects.create(
            service_name=service_name, category=category,
            service_price=service_price, estimated_time=estimated_time,
            service_description=service_description,
        )

        messages.success(request, 'Service created successfully.')
        return redirect('services_list')

    return redirect('services_list')


def update_service(request, service_id):
    service = get_object_or_404(Service_db, id=service_id)

    if request.method == 'POST':
        service_name        = request.POST.get('service_name', '').strip()
        category_id         = request.POST.get('category', '').strip()
        service_price       = request.POST.get('service_price', '').strip()
        estimated_time      = request.POST.get('estimated_time', '').strip()
        service_description = request.POST.get('service_description', '').strip()
        status              = request.POST.get('status') == 'true'

        if not all([service_name, category_id, service_price, estimated_time, service_description]):
            messages.error(request, 'All fields are required.')
            return redirect('services_list')

        category = get_object_or_404(Category_db, id=category_id)

        if Service_db.objects.filter(service_name=service_name, category=category).exclude(id=service_id).exists():
            messages.error(request, 'This service already exists under the selected category.')
            return redirect('services_list')

        service.service_name        = service_name
        service.category            = category
        service.service_price       = service_price
        service.estimated_time      = estimated_time
        service.service_description = service_description
        service.status              = status
        service.save()

        messages.success(request, 'Service updated successfully.')
        return redirect('services_list')

    return redirect('services_list')


def delete_service(request, service_id):
    service = get_object_or_404(Service_db, id=service_id)
    service.delete()
    messages.success(request, f'Service "{service.get_service_name_display()}" has been deleted.')
    return redirect('services_list')


def view_service(request, service_id):
    service    = get_object_or_404(Service_db, id=service_id)
    categories = Category_db.objects.filter(status='active')
    return render(request, 'admin/admin_service_detail.html', {'service': service, 'categories': categories})


# ─────────────────────────────────────────────
# STORES
# ─────────────────────────────────────────────
def generate_store_username():
    last_store = Store_db.objects.order_by('-id').first()
    if last_store:
        try:
            last_num = int(last_store.username.replace('STORE', ''))
            new_num  = last_num + 1
        except ValueError:
            new_num = Store_db.objects.count() + 1
    else:
        new_num = 1
    return f"STORE{str(new_num).zfill(3)}"


def stores_list(request):
    stores          = Store_db.objects.select_related('service_centre').order_by('-created_at')
    service_centres = ServiceCentre_db.objects.filter(status='active')
    return render(request, 'admin/admin_store.html', {
        'stores': stores, 'service_centres': service_centres,
    })


def add_store(request):
    if request.method == 'POST':
        owner_full_name   = request.POST.get('owner_full_name', '').strip()
        owner_email       = request.POST.get('owner_email', '').strip()
        owner_phone       = request.POST.get('owner_phone', '').strip()
        store_name        = request.POST.get('store_name', '').strip()
        location          = request.POST.get('location', '').strip()
        address           = request.POST.get('address', '').strip()
        pincode           = request.POST.get('pincode', '').strip() or None   # ← NEW
        service_centre_id = request.POST.get('service_centre', '').strip()

        if not all([owner_full_name, owner_email, owner_phone, store_name, location, service_centre_id]):
            messages.error(request, 'All required fields must be filled.')
            return redirect('stores_list')

        if Store_db.objects.filter(owner_email=owner_email).exists():
            messages.error(request, 'A store with this email already exists.')
            return redirect('stores_list')

        service_centre = get_object_or_404(ServiceCentre_db, id=service_centre_id)
        username = generate_store_username()
        password = generate_password()

        Store_db.objects.create(
            service_centre=service_centre, store_code=f"STR-{username}",
            username=username, password=password,
            owner_full_name=owner_full_name, owner_phone=owner_phone,
            owner_email=owner_email, store_name=store_name,
            location=location, address=address,
            pincode=pincode,                                                   # ← NEW
            status='active', is_active=True,
        )

        messages.success(request, f'Store "{store_name}" created successfully. Username: {username}')
        return redirect('stores_list')

    return redirect('stores_list')


def update_store(request, store_id):
    store = get_object_or_404(Store_db, id=store_id)

    if request.method == 'POST':
        owner_full_name = request.POST.get('owner_full_name', '').strip()
        owner_email     = request.POST.get('owner_email', '').strip()
        owner_phone     = request.POST.get('owner_phone', '').strip()
        store_name      = request.POST.get('store_name', '').strip()
        location        = request.POST.get('location', '').strip()
        address         = request.POST.get('address', '').strip()
        pincode         = request.POST.get('pincode', '').strip() or None      # ← NEW
        status          = request.POST.get('status', 'active')

        if not all([owner_full_name, owner_email, owner_phone, store_name, location]):
            messages.error(request, 'All required fields must be filled.')
            return redirect('stores_list')

        if Store_db.objects.filter(owner_email=owner_email).exclude(id=store_id).exists():
            messages.error(request, 'Another store already uses this email.')
            return redirect('stores_list')

        store.owner_full_name = owner_full_name
        store.owner_email     = owner_email
        store.owner_phone     = owner_phone
        store.store_name      = store_name
        store.location        = location
        store.address         = address
        store.pincode         = pincode                                        # ← NEW
        store.status          = status
        store.save()

        messages.success(request, f'Store "{store_name}" updated successfully.')
        return redirect('stores_list')

    return redirect('stores_list')


def admin_store_detail(request, store_id):
    from django.db.models import Sum, Count

    store = get_object_or_404(Store_db, id=store_id)

    orders = (
        ServiceOrder_db.objects
        .filter(store=store)
        .select_related('customer')
        .order_by('-created_at')
    )

    customers = (
        Customer_db.objects
        .filter(store=store)
        .annotate(order_count=Count('orders'))
        .order_by('-created_at')
    )

    collection_points = CollectionPoint_db.objects.filter(store=store).order_by('-created_at')

    total_revenue   = orders.aggregate(s=Sum('total_amount'))['s'] or 0
    order_count     = orders.count()
    customer_count  = customers.count()
    cp_count        = collection_points.count()
    pending_count   = orders.filter(order_status='Pending').count()
    delivered_count = orders.filter(order_status='Delivered').count()

    if request.method == 'POST' and request.POST.get('action') == 'edit':
        store.store_name      = request.POST.get('store_name', store.store_name).strip()
        store.owner_full_name = request.POST.get('owner_full_name', store.owner_full_name).strip()
        store.owner_phone     = request.POST.get('owner_phone', store.owner_phone).strip()
        store.owner_email     = request.POST.get('owner_email', store.owner_email).strip()
        store.location        = request.POST.get('location', store.location).strip()
        store.address         = request.POST.get('address', store.address or '').strip()
        store.pincode         = request.POST.get('pincode', '').strip() or None   # ← NEW
        store.status          = request.POST.get('status', store.status)
        store.save()
        messages.success(request, f'Store "{store.store_name}" updated successfully.')
        return redirect('admin_store_detail', store_id=store.id)

    return render(request, 'admin/admin_store_detail.html', {
        'store':             store,
        'orders':            orders,
        'customers':         customers,
        'collection_points': collection_points,
        'total_revenue':     total_revenue,
        'order_count':       order_count,
        'customer_count':    customer_count,
        'cp_count':          cp_count,
        'pending_count':     pending_count,
        'delivered_count':   delivered_count,
    })


def delete_store(request, store_id):
    store = get_object_or_404(Store_db, id=store_id)
    store.delete()
    messages.success(request, 'Store deleted successfully.')
    return redirect('stores_list')


# ─────────────────────────────────────────────
# COLLECTION POINTS
# ─────────────────────────────────────────────
def generate_cp_code():
    last = CollectionPoint_db.objects.order_by('-id').first()
    if last:
        try:
            num = int(last.collection_point_code.replace('CP', '')) + 1
        except ValueError:
            num = CollectionPoint_db.objects.count() + 1
    else:
        num = 1
    return f"CP{str(num).zfill(3)}"


def generate_cp_username():
    last = CollectionPoint_db.objects.order_by('-id').first()
    if last:
        try:
            num = int(last.username.replace('CPOINT', '')) + 1
        except ValueError:
            num = CollectionPoint_db.objects.count() + 1
    else:
        num = 1
    return f"CPOINT{str(num).zfill(3)}"


def _make_cp_qr_image(cp_code):
    """
    Generates a QR code for a collection point.
    Encodes: {SITE_URL}/qr?barcode=CP-001
    Returns a ContentFile (PNG).
    """
    import qrcode
    from io import BytesIO
    from django.core.files.base import ContentFile

    site_url = settings.SITE_URL.rstrip('/')
    qr_url   = f"{site_url}/qr?barcode={cp_code}"

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(qr_url)
    qr.make(fit=True)

    img    = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    img.save(buffer, format='PNG')
    return ContentFile(buffer.getvalue())


def collection_points_list(request):
    collection_points = CollectionPoint_db.objects.select_related(
        'store', 'service_centre'
    ).filter(is_active=True).order_by('-created_at')

    stores          = Store_db.objects.filter(status='active')
    service_centres = ServiceCentre_db.objects.filter(status='active')

    # Attach the full QR URL to each CP so the template can display it
    site_url = settings.SITE_URL.rstrip('/')
    for cp in collection_points:
        cp.qr_url = f"{site_url}/qr?barcode={cp.collection_point_code}"

    return render(request, 'admin/admin_collection_point.html', {
        'collection_points': collection_points,
        'stores':            stores,
        'service_centres':   service_centres,
    })


def add_collection_point(request):
    if request.method == 'POST':
        operator_full_name    = request.POST.get('operator_full_name', '').strip()
        operator_email        = request.POST.get('operator_email', '').strip()
        operator_phone        = request.POST.get('operator_phone', '').strip()
        collection_point_name = request.POST.get('collection_point_name', '').strip()
        point_type            = request.POST.get('point_type', 'store')
        location              = request.POST.get('location', '').strip()
        address               = request.POST.get('address', '').strip()
        pincode               = request.POST.get('pincode', '').strip() or None   # ← NEW
        store_id              = request.POST.get('store') or None
        service_centre_id     = request.POST.get('service_centre') or None

        if not all([operator_full_name, operator_email, operator_phone, collection_point_name, location]):
            messages.error(request, 'All required fields must be filled.')
            return redirect('collection_points_list')

        if CollectionPoint_db.objects.filter(operator_email=operator_email).exists():
            messages.error(request, 'A collection point with this email already exists.')
            return redirect('collection_points_list')

        store          = get_object_or_404(Store_db, id=store_id) if store_id else None
        service_centre = get_object_or_404(ServiceCentre_db, id=service_centre_id) if service_centre_id else None

        username = generate_cp_username()
        password = generate_password()
        cp_code  = generate_cp_code()

        cp = CollectionPoint_db.objects.create(
            collection_point_code = cp_code,
            username              = username,
            password              = password,
            operator_full_name    = operator_full_name,
            operator_email        = operator_email,
            operator_phone        = operator_phone,
            collection_point_name = collection_point_name,
            point_type            = point_type,
            store                 = store,
            service_centre        = service_centre,
            location              = location,
            address               = address,
            pincode               = pincode,                                       # ← NEW
            status                = 'active',
            is_active             = True,
        )

        qr_file = _make_cp_qr_image(cp_code)
        cp.qr_code.save(f"qr_{cp_code}.png", qr_file, save=True)

        messages.success(request, f'Collection point "{collection_point_name}" created. Code: {cp_code} | Username: {username}')
        return redirect('collection_points_list')

    return redirect('collection_points_list')


def update_collection_point(request, cp_id):
    cp = get_object_or_404(CollectionPoint_db, id=cp_id)

    if request.method == 'POST':
        operator_full_name    = request.POST.get('operator_full_name', '').strip()
        operator_email        = request.POST.get('operator_email', '').strip()
        operator_phone        = request.POST.get('operator_phone', '').strip()
        collection_point_name = request.POST.get('collection_point_name', '').strip()
        point_type            = request.POST.get('point_type', 'store')
        location              = request.POST.get('location', '').strip()
        address               = request.POST.get('address', '').strip()
        pincode               = request.POST.get('pincode', '').strip() or None   # ← NEW
        status                = request.POST.get('status', 'active')
        store_id              = request.POST.get('store') or None
        service_centre_id     = request.POST.get('service_centre') or None

        if not all([operator_full_name, operator_email, operator_phone, collection_point_name, location]):
            messages.error(request, 'All required fields must be filled.')
            return redirect('collection_points_list')

        if CollectionPoint_db.objects.filter(operator_email=operator_email).exclude(id=cp_id).exists():
            messages.error(request, 'Another collection point already uses this email.')
            return redirect('collection_points_list')

        cp.operator_full_name    = operator_full_name
        cp.operator_email        = operator_email
        cp.operator_phone        = operator_phone
        cp.collection_point_name = collection_point_name
        cp.point_type            = point_type
        cp.location              = location
        cp.address               = address
        cp.pincode               = pincode                                         # ← NEW
        cp.status                = status
        cp.store                 = get_object_or_404(Store_db, id=store_id) if store_id else None
        cp.service_centre        = get_object_or_404(ServiceCentre_db, id=service_centre_id) if service_centre_id else None
        cp.save()

        messages.success(request, f'Collection point "{collection_point_name}" updated successfully.')
        return redirect('collection_points_list')

    return redirect('collection_points_list')


def admin_cp_detail(request, cp_id):
    from django.db.models import Sum, Count

    cp = get_object_or_404(CollectionPoint_db, id=cp_id)

    orders = (
        ServiceOrder_db.objects
        .filter(collection_point=cp)
        .select_related('customer', 'store')
        .order_by('-created_at')
    )

    customers = (
        Customer_db.objects
        .filter(orders__collection_point=cp)
        .annotate(order_count=Count('orders'))
        .distinct()
        .order_by('-created_at')
    )

    total_revenue   = orders.aggregate(s=Sum('total_amount'))['s'] or 0
    order_count     = orders.count()
    customer_count  = customers.count()
    pending_count   = orders.filter(order_status='Pending').count()
    delivered_count = orders.filter(order_status='Delivered').count()

    if request.method == 'POST' and request.POST.get('action') == 'edit':
        cp.collection_point_name = request.POST.get('collection_point_name', cp.collection_point_name).strip()
        cp.operator_full_name    = request.POST.get('operator_full_name', cp.operator_full_name).strip()
        cp.operator_phone        = request.POST.get('operator_phone', cp.operator_phone).strip()
        cp.operator_email        = request.POST.get('operator_email', cp.operator_email).strip()
        cp.location              = request.POST.get('location', cp.location).strip()
        cp.address               = request.POST.get('address', cp.address or '').strip()
        cp.pincode               = request.POST.get('pincode', '').strip() or None   # ← NEW
        cp.status                = request.POST.get('status', cp.status)
        cp.save()
        messages.success(request, f'Collection point "{cp.collection_point_name}" updated successfully.')
        return redirect('admin_cp_detail', cp_id=cp.id)

    return render(request, 'admin/admin_cp_detail.html', {
        'cp':             cp,
        'orders':         orders,
        'customers':      customers,
        'total_revenue':  total_revenue,
        'order_count':    order_count,
        'customer_count': customer_count,
        'pending_count':  pending_count,
        'delivered_count': delivered_count,
    })


def delete_collection_point(request, cp_id):
    cp = get_object_or_404(CollectionPoint_db, id=cp_id)
    cp.is_active = False
    cp.status    = 'inactive'
    cp.save()
    messages.success(request, f'Collection point "{cp.collection_point_name}" has been removed.')
    return redirect('collection_points_list')


# ─────────────────────────────────────────────
# SCANNERS
# ─────────────────────────────────────────────

def _make_qr_image(barcode_value):
    """
    Generates a QR code image that encodes:
        {SITE_URL}/qr?barcode=TAG-001
    Returns a ContentFile (PNG).
    """
    import qrcode
    from io import BytesIO
    from django.core.files.base import ContentFile

    site_url = settings.SITE_URL.rstrip('/')
    qr_url   = f"{site_url}/qr?barcode={barcode_value}"

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(qr_url)
    qr.make(fit=True)

    img    = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    img.save(buffer, format='PNG')
    return ContentFile(buffer.getvalue())


def scanners_list(request):
    scanners = Scanner_db.objects.select_related('current_order').order_by('scanner_label')

    # Attach the full QR URL to each scanner so the template can display it
    site_url = settings.SITE_URL.rstrip('/')
    for s in scanners:
        s.qr_url = f"{site_url}/qr?barcode={s.scanner_label}"

    return render(request, 'admin/admin_scanners.html', {
        'scanners':         scanners,
        'available_count':  scanners.filter(status='available').count(),
        'in_use_count':     scanners.filter(status='in_use').count(),
        'completed_count':  scanners.filter(status='completed').count(),
        'total_count':      scanners.count(),
    })


def bulk_create_scanners(request):
    if request.method == 'POST':
        prefix = request.POST.get('prefix', 'TAG').strip().upper()
        count  = int(request.POST.get('count', 1))

        last_scanner = Scanner_db.objects.filter(
            scanner_label__startswith=f"{prefix}-"
        ).order_by('-id').first()

        if last_scanner:
            try:
                last_num = int(last_scanner.scanner_label.split('-')[-1])
            except ValueError:
                last_num = 0
        else:
            last_num = 0

        start = last_num + 1
        created, skipped = [], []

        for i in range(start, start + count):
            label = f"{prefix}-{str(i).zfill(3)}"

            if Scanner_db.objects.filter(scanner_label=label).exists():
                skipped.append(label)
                continue

            scanner = Scanner_db(scanner_label=label, scanner_code=label, status='available')
            scanner.save()

            # QR encodes: {SITE_URL}/qr?barcode=TAG-001
            qr_file = _make_qr_image(label)
            scanner.qr_code.save(f"qr_{label}.png", qr_file, save=True)
            created.append(label)

        if created:
            messages.success(request, f'{len(created)} scanner(s) created: {created[0]} → {created[-1]}')
        if skipped:
            messages.warning(request, f'Skipped {len(skipped)} duplicate(s): {", ".join(skipped)}')

    return redirect('scanners_list')


def delete_scanner(request, scanner_id):
    scanner = get_object_or_404(Scanner_db, id=scanner_id)

    if scanner.status == 'in_use':
        messages.error(request, f'Cannot delete "{scanner.scanner_label}" — it is currently in use.')
        return redirect('scanners_list')

    label = scanner.scanner_label
    scanner.delete()
    messages.success(request, f'Scanner "{label}" deleted successfully.')
    return redirect('scanners_list')


def reset_scanner(request, scanner_id):
    scanner = get_object_or_404(Scanner_db, id=scanner_id)

    if scanner.status != 'completed':
        messages.error(request, f'"{scanner.scanner_label}" is not in completed state.')
        return redirect('scanners_list')

    scanner.reset()
    messages.success(request, f'Scanner "{scanner.scanner_label}" reset and is now available for reuse.')
    return redirect('scanners_list')


def download_scanner_qr_zip(request):
    ids = request.GET.get('ids', '')

    if ids == 'all':
        scanners = Scanner_db.objects.all()
    else:
        id_list  = [int(x) for x in ids.split(',') if x.strip().isdigit()]
        if not id_list:
            messages.error(request, 'No valid scanner IDs provided.')
            return redirect('scanners_list')
        scanners = Scanner_db.objects.filter(id__in=id_list)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as zf:
        for scanner in scanners:
            if scanner.qr_code:
                try:
                    with scanner.qr_code.open('rb') as f:
                        zf.writestr(f"{scanner.scanner_label}.png", f.read())
                except Exception:
                    pass

    buffer.seek(0)
    response = HttpResponse(buffer, content_type='application/zip')
    response['Content-Disposition'] = 'attachment; filename="scanner_qr_codes.zip"'
    return response

def admin_all_orders(request):
    from django.db.models import Sum
    from django.core.paginator import Paginator

    orders = (
        ServiceOrder_db.objects
        .select_related('customer', 'store', 'collection_point', 'service')
        .prefetch_related('items__service')
        .order_by('-created_at')
    )

    # ── Filters ───────────────────────────────────────────────────────────
    order_status   = request.GET.get('order_status', '').strip()
    payment_status = request.GET.get('payment_status', '').strip()
    from_date      = request.GET.get('from_date', '').strip()
    to_date        = request.GET.get('to_date', '').strip()

    if order_status:
        orders = orders.filter(order_status=order_status)
    if payment_status:
        orders = orders.filter(payment_status=payment_status)
    if from_date:
        orders = orders.filter(created_at__date__gte=from_date)
    if to_date:
        orders = orders.filter(created_at__date__lte=to_date)

    # ── KPIs (always from full dataset, not filtered) ─────────────────────
    all_orders       = ServiceOrder_db.objects.all()
    total_orders     = all_orders.count()
    pending_orders   = all_orders.filter(order_status='Pending').count()
    delivered_orders = all_orders.filter(order_status='Delivered').count()
    total_revenue    = all_orders.aggregate(t=Sum('total_amount'))['t'] or 0

    # ── Pagination ────────────────────────────────────────────────────────
    paginator   = Paginator(orders, 15)
    page_number = request.GET.get('page')
    orders      = paginator.get_page(page_number)

    return render(request, 'admin/admin_all_orders.html', {
        'orders':           orders,
        'total_orders':     total_orders,
        'pending_orders':   pending_orders,
        'delivered_orders': delivered_orders,
        'total_revenue':    total_revenue,
    })

def admin_store_orders(request):
    from django.db.models import Sum
    from django.core.paginator import Paginator

    orders = (
        ServiceOrder_db.objects
        .select_related('customer', 'store', 'service')
        .prefetch_related('items__service')
        .filter(collection_point__isnull=True)  # store orders only
        .order_by('-created_at')
    )

    # ── Filters ───────────────────────────────────────────────────────────
    order_status   = request.GET.get('order_status', '').strip()
    payment_status = request.GET.get('payment_status', '').strip()
    from_date      = request.GET.get('from_date', '').strip()
    to_date        = request.GET.get('to_date', '').strip()
    store_id       = request.GET.get('store', '').strip()

    if order_status:
        orders = orders.filter(order_status=order_status)
    if payment_status:
        orders = orders.filter(payment_status=payment_status)
    if from_date:
        orders = orders.filter(created_at__date__gte=from_date)
    if to_date:
        orders = orders.filter(created_at__date__lte=to_date)
    if store_id:
        orders = orders.filter(store__id=store_id)

    # ── KPIs (store orders only, unfiltered) ──────────────────────────────
    base_qs          = ServiceOrder_db.objects.filter(collection_point__isnull=True)
    total_orders     = base_qs.count()
    pending_orders   = base_qs.filter(order_status='Pending').count()
    delivered_orders = base_qs.filter(order_status='Delivered').count()
    total_revenue    = base_qs.aggregate(t=Sum('total_amount'))['t'] or 0

    # ── Pagination ────────────────────────────────────────────────────────
    paginator   = Paginator(orders, 15)
    page_number = request.GET.get('page')
    orders      = paginator.get_page(page_number)

    stores = Store_db.objects.filter(status='active').order_by('store_name')

    return render(request, 'admin/admin_store_orders.html', {
        'orders':           orders,
        'total_orders':     total_orders,
        'pending_orders':   pending_orders,
        'delivered_orders': delivered_orders,
        'total_revenue':    total_revenue,
        'stores':           stores,
    })

def admin_customers(request):
    from django.db.models import Count, Q
    from django.core.paginator import Paginator

    search = request.GET.get('search', '').strip()

    customers = (
        Customer_db.objects
        .select_related('store')
        .annotate(order_count=Count('orders'))
        .order_by('-created_at')
    )

    if search:
        customers = customers.filter(
            Q(customer_name__icontains=search) | Q(phone__icontains=search)
        )

    # ── KPIs ──────────────────────────────────────────────────────────────
    total_customers    = Customer_db.objects.count()
    customers_today    = Customer_db.objects.filter(created_at__date=timezone.now().date()).count()
    customers_with_orders = Customer_db.objects.filter(orders__isnull=False).distinct().count()

    # ── Pagination ────────────────────────────────────────────────────────
    paginator   = Paginator(customers, 15)
    page_number = request.GET.get('page')
    customers   = paginator.get_page(page_number)

    return render(request, 'admin/admin_customers.html', {
        'customers':              customers,
        'total_customers':        total_customers,
        'customers_today':        customers_today,
        'customers_with_orders':  customers_with_orders,
        'search':                 search,
    })

    
def admin_view_service_centre(request, centre_id):
    centre = get_object_or_404(ServiceCentre_db, id=centre_id)

    stores            = Store_db.objects.filter(service_centre=centre)
    collection_points = CollectionPoint_db.objects.filter(
        models.Q(service_centre=centre) | models.Q(store__in=stores)
    ).distinct()

    all_orders = ServiceOrder_db.objects.filter(store__in=stores).select_related('customer', 'store')

    return render(request, 'admin/admin_service_centre_detail.html', {
        'centre':             centre,
        'stores':             stores,
        'collection_points':  collection_points,
        'total_stores':       stores.count(),
        'total_collection_points': collection_points.count(),
        'total_orders':       all_orders.count(),
        'total_revenue':      all_orders.aggregate(s=Sum('total_amount'))['s'] or 0,
        'recent_orders':      all_orders.order_by('-created_at')[:10],
        'pending_orders':     all_orders.filter(order_status='Pending').order_by('-created_at')[:10],
        'completed_orders':   all_orders.filter(order_status='Delivered').order_by('-created_at')[:10],
    })




def admin_customer_detail(request, customer_id):
    from django.db.models import Sum, Count
    from decimal import Decimal

    customer = get_object_or_404(Customer_db, id=customer_id)

    orders = ServiceOrder_db.objects.filter(
        customer=customer
    ).select_related('service', 'service__category').order_by('-created_at')

    stats = orders.aggregate(
        total_spent  = Sum('total_amount'),
        total_orders = Count('id'),
    )
    total_spent  = stats['total_spent']  or Decimal('0')
    total_orders = stats['total_orders'] or 0
    delivered    = orders.filter(order_status='Delivered').count()
    pending      = orders.filter(order_status='Pending').count()

    return render(request, 'admin/admin_customer_detail.html', {
        'customer':     customer,
        'orders':       orders,
        'total_spent':  total_spent,
        'total_orders': total_orders,
        'delivered':    delivered,
        'pending':      pending,
    })


def admin_invoices(request):
    from django.db.models import Q, Sum
    from django.core.paginator import Paginator

    orders = (
        ServiceOrder_db.objects
        .select_related('customer', 'store', 'collection_point')
        .prefetch_related('transactions')
        .order_by('-created_at')
    )

    # ── Filters ───────────────────────────────────────────────────────────
    q              = request.GET.get('q', '').strip()
    payment_status = request.GET.get('payment_status', '').strip()
    order_type     = request.GET.get('order_type', '').strip()
    from_date      = request.GET.get('from_date', '').strip()
    to_date        = request.GET.get('to_date', '').strip()

    if q:
        orders = orders.filter(
            Q(order_id__icontains=q) |
            Q(customer__customer_name__icontains=q) |
            Q(customer__phone__icontains=q) |
            Q(store__store_name__icontains=q)
        )
    if payment_status:
        orders = orders.filter(payment_status=payment_status)

    # FIX: filter by collection_point FK presence, not order_type string field
    if order_type == 'store':
        orders = orders.filter(collection_point__isnull=True)
    elif order_type == 'collection_point':
        orders = orders.filter(collection_point__isnull=False)

    if from_date:
        orders = orders.filter(created_at__date__gte=from_date)
    if to_date:
        orders = orders.filter(created_at__date__lte=to_date)

    # ── KPIs (unfiltered) ─────────────────────────────────────────────────
    all_orders     = ServiceOrder_db.objects.all()
    total_invoices = all_orders.count()
    paid_count     = all_orders.filter(payment_status='Paid').count()
    due_count      = all_orders.exclude(payment_status='Paid').count()
    total_revenue  = all_orders.aggregate(t=Sum('total_amount'))['t'] or 0

    # ── Pagination ────────────────────────────────────────────────────────
    paginator   = Paginator(orders, 15)
    page_number = request.GET.get('page')
    orders      = paginator.get_page(page_number)

    return render(request, 'admin/admin_invoices.html', {
        'orders':         orders,
        'total_invoices': total_invoices,
        'paid_count':     paid_count,
        'due_count':      due_count,
        'total_revenue':  total_revenue,
    })

from django.contrib.auth import update_session_auth_hash

def update_password(request):
    if request.method != 'POST':
        return redirect('admin_settings')

    current = request.POST.get('current_password', '').strip()
    new_pw  = request.POST.get('new_password', '').strip()
    confirm = request.POST.get('confirm_password', '').strip()

    user = request.user

    if not user.is_authenticated:
        return redirect('admin_login')

    if not user.check_password(current):
        messages.error(request, 'Current password is incorrect.')
    elif new_pw != confirm:
        messages.error(request, 'New passwords do not match.')
    elif len(new_pw) < 6:
        messages.error(request, 'Password must be at least 6 characters.')
    else:
        user.set_password(new_pw)
        user.save()
        update_session_auth_hash(request, user)  # keeps user logged in after password change
        messages.success(request, 'Password changed successfully.')

    return redirect('admin_settings')

from django.contrib.auth.decorators import login_required

@login_required(login_url='admin_login')
def admin_settings(request):
    return render(request, 'admin/admin_settings.html', {'admin': request.user})



@login_required
def admin_cp_orders(request):
    from django.db.models import Q, Sum
    from django.core.paginator import Paginator

    orders_qs = (
        ServiceOrder_db.objects
        .filter(collection_point__isnull=False)
        .select_related('customer', 'store', 'service', 'collection_point')
        .prefetch_related('items__service')
        .order_by('-created_at')
    )

    # Filters
    q              = request.GET.get('q', '').strip()
    order_status   = request.GET.get('order_status', '')
    payment_status = request.GET.get('payment_status', '')
    from_date      = request.GET.get('from_date', '')
    to_date        = request.GET.get('to_date', '')
    store_filter   = request.GET.get('store', '')

    if q:
        orders_qs = orders_qs.filter(
            Q(order_id__icontains=q) |
            Q(customer__customer_name__icontains=q) |
            Q(customer__phone__icontains=q) |
            Q(collection_point__collection_point_name__icontains=q)
        )
    if order_status:
        orders_qs = orders_qs.filter(order_status=order_status)
    if payment_status:
        orders_qs = orders_qs.filter(payment_status=payment_status)
    if from_date:
        orders_qs = orders_qs.filter(created_at__date__gte=from_date)
    if to_date:
        orders_qs = orders_qs.filter(created_at__date__lte=to_date)
    if store_filter:
        orders_qs = orders_qs.filter(store__id=store_filter)

    base_qs         = ServiceOrder_db.objects.filter(collection_point__isnull=False)
    total_orders    = base_qs.count()
    pending_orders  = base_qs.filter(order_status='Pending').count()
    delivered_orders = base_qs.filter(order_status='Delivered').count()
    total_revenue   = base_qs.aggregate(t=Sum('total_amount'))['t'] or 0

    stores = Store_db.objects.filter(is_active=True).order_by('store_name')

    paginator   = Paginator(orders_qs, 15)
    page_number = request.GET.get('page')
    orders      = paginator.get_page(page_number)

    return render(request, 'admin/admin_cp_orders.html', {
        'orders':          orders,
        'total_orders':    total_orders,
        'pending_orders':  pending_orders,
        'delivered_orders': delivered_orders,
        'total_revenue':   total_revenue,
        'stores':          stores,
    })

@login_required
def admin_sales_report(request):
    from django.db.models import Q, Sum, Count
    from django.core.paginator import Paginator

    # ── GET params ────────────────────────────────────────────────────────
    q              = request.GET.get('q', '').strip()          # ← NEW
    start_date     = request.GET.get('start_date', '').strip()
    end_date       = request.GET.get('end_date', '').strip()
    payment_status = request.GET.get('payment_status', 'all')
    payment_method = request.GET.get('payment_method', 'all')
    store_filter   = request.GET.get('store', '').strip()

    orders_qs = ServiceOrder_db.objects.select_related(
        'customer', 'store', 'collection_point', 'service'
    ).prefetch_related('items__service', 'transactions').order_by('-created_at')

    # ── Search filter ─────────────────────────────────────────────────────
    if q:                                                      # ← NEW
        orders_qs = orders_qs.filter(
            Q(order_id__icontains=q) |
            Q(customer__customer_name__icontains=q) |
            Q(customer__phone__icontains=q) |
            Q(store__store_name__icontains=q)
        )

    # ── Date filtering ────────────────────────────────────────────────────
    if start_date:
        orders_qs = orders_qs.filter(created_at__date__gte=start_date)
    if end_date:
        orders_qs = orders_qs.filter(created_at__date__lte=end_date)

    # ── Other filters ─────────────────────────────────────────────────────
    if payment_status and payment_status != 'all':
        orders_qs = orders_qs.filter(payment_status=payment_status)
    if payment_method and payment_method != 'all':
        orders_qs = orders_qs.filter(transactions__payment_method=payment_method).distinct()
    if store_filter:
        orders_qs = orders_qs.filter(store__id=store_filter)

    # ── KPIs ──────────────────────────────────────────────────────────────
    total_orders  = orders_qs.count()
    total_revenue = orders_qs.aggregate(t=Sum('total_amount'))['t'] or 0
    store_orders  = orders_qs.filter(collection_point__isnull=True).count()
    cp_orders     = orders_qs.filter(collection_point__isnull=False).count()

    kpis = {
        'total_orders':  total_orders,
        'total_revenue': total_revenue,
        'store_orders':  store_orders,
        'cp_orders':     cp_orders,
    }

    # ── Build rows ────────────────────────────────────────────────────────
    order_rows = []
    for order in orders_qs:
        total = float(order.total_amount or 0)
        if order.payment_status == 'Paid':
            amount_paid = total
        elif order.payment_status == 'Advance':
            amount_paid = float(order.advance_amount or 0)
        else:
            amount_paid = 0.0
        balance_due = round(total - amount_paid, 2)

        last_txn   = order.transactions.order_by('transaction_no').last()
        pay_method = last_txn.payment_method if last_txn else 'cash'

        order_rows.append({
            'order_id':         order.order_id,
            'date':             order.created_at,
            'store':            order.store,
            'collection_point': order.collection_point,
            'customer':         order.customer,
            'product_type':     order.product_type,
            'payment_method':   pay_method,
            'payment_status':   order.payment_status,
            'order_status':     order.order_status,
            'total':            total,
            'amount_paid':      amount_paid,
            'balance_due':      balance_due,
        })

    stores = Store_db.objects.filter(is_active=True).order_by('store_name')

    # Resolve store name for export title
    store_name = ''
    if store_filter:
        try:
            store_name = Store_db.objects.get(id=store_filter).store_name
        except Store_db.DoesNotExist:
            store_name = ''

    paginator   = Paginator(order_rows, 20)
    page_number = request.GET.get('page')
    orders      = paginator.get_page(page_number)

    return render(request, 'admin/admin_sales_report.html', {
        'orders':         orders,
        'kpis':           kpis,
        'q':              q,
        'start_date':     start_date,
        'end_date':       end_date,
        'payment_status': payment_status,
        'payment_method': payment_method,
        'store_filter':   store_filter,
        'store_name':     store_name,          # ← NEW
        'stores':         stores,
    })


@login_required(login_url='admin_login')
def admin_best_service_report(request):
    from django.db.models import Sum, Count
    from datetime import timedelta

    today = timezone.now().date()

    day_filter  = request.GET.get('day_filter', '').strip()
    start_date  = request.GET.get('start_date', '').strip()
    end_date    = request.GET.get('end_date', '').strip()

    orders_qs = ServiceOrder_db.objects.all()

    # ── Quick filter ──────────────────────────────────────────────────────
    if day_filter == 'today':
        orders_qs = orders_qs.filter(created_at__date=today)
    elif day_filter == 'yesterday':
        orders_qs = orders_qs.filter(created_at__date=today - timedelta(days=1))
    elif day_filter == 'last_7_days':
        orders_qs = orders_qs.filter(created_at__date__gte=today - timedelta(days=7))
    elif day_filter == 'last_30_days':
        orders_qs = orders_qs.filter(created_at__date__gte=today - timedelta(days=30))

    # ── Custom date range ─────────────────────────────────────────────────
    if start_date:
        orders_qs = orders_qs.filter(created_at__date__gte=start_date)
    if end_date:
        orders_qs = orders_qs.filter(created_at__date__lte=end_date)

    # ── Aggregate by service via ServiceOrderItem_db ──────────────────────
    from app.models import ServiceOrderItem_db
    items_qs = ServiceOrderItem_db.objects.filter(
        order__in=orders_qs,
        service__isnull=False
    ).values(
        'service__id',
        'service__service_name',
        'service__category__category_name',
    ).annotate(
        total_qty=Count('id'),
        total_orders=Count('order', distinct=True),
        total_revenue=Sum('price'),
    ).order_by('-total_revenue')[:10]

    services = list(items_qs)

    kpis = {
        'total_services': len(services),
        'total_quantity':  sum(s['total_qty'] for s in services),
        'total_revenue':   sum(s['total_revenue'] or 0 for s in services),
        'total_orders':    sum(s['total_orders'] for s in services),
    }

    return render(request, 'admin/admin_best_service_report.html', {
        'services':   services,
        'kpis':       kpis,
        'day_filter': day_filter,
        'start_date': start_date,
        'end_date':   end_date,
    })

@login_required(login_url='admin_login')
def admin_invoice_report(request):
    from django.db.models import Q, Sum
    from django.core.paginator import Paginator
    from datetime import datetime, timedelta
    from decimal import Decimal

    today = timezone.now().date()

    # ── GET params ────────────────────────────────────────────────────────
    day_filter     = request.GET.get('day_filter', '').strip()
    start_date     = request.GET.get('start_date', '').strip()
    end_date       = request.GET.get('end_date', '').strip()
    payment_status = request.GET.get('payment_status', '').strip()
    order_type     = request.GET.get('order_type', '').strip()
    q              = request.GET.get('q', '').strip()

    orders_qs = (
        ServiceOrder_db.objects
        .select_related('customer', 'store', 'collection_point')
        .prefetch_related('transactions')
        .order_by('-created_at')
    )

    # ── Quick date filter ─────────────────────────────────────────────────
    if day_filter == 'today':
        orders_qs = orders_qs.filter(created_at__date=today)
    elif day_filter == 'yesterday':
        orders_qs = orders_qs.filter(created_at__date=today - timedelta(days=1))
    elif day_filter == 'last_7_days':
        orders_qs = orders_qs.filter(created_at__date__gte=today - timedelta(days=7))
    elif day_filter == 'last_30_days':
        orders_qs = orders_qs.filter(created_at__date__gte=today - timedelta(days=30))

    # ── Custom date range ─────────────────────────────────────────────────
    if start_date:
        orders_qs = orders_qs.filter(created_at__date__gte=start_date)
    if end_date:
        orders_qs = orders_qs.filter(created_at__date__lte=end_date)

    # ── Other filters ─────────────────────────────────────────────────────
    if payment_status:
        orders_qs = orders_qs.filter(payment_status=payment_status)
    if order_type:
        orders_qs = orders_qs.filter(order_type=order_type)
    if q:
        orders_qs = orders_qs.filter(
            Q(order_id__icontains=q) |
            Q(customer__customer_name__icontains=q) |
            Q(customer__phone__icontains=q)
        )

    # ── KPIs from the FILTERED queryset ───────────────────────────────────
    total_amount = orders_qs.aggregate(t=Sum('total_amount'))['t'] or Decimal('0')

    total_paid = Decimal('0')
    total_due  = Decimal('0')
    for order in orders_qs:
        paid = order.amount_paid   # uses model property
        due  = order.balance_due   # uses model property
        total_paid += Decimal(str(paid))
        total_due  += Decimal(str(due))

    kpis = {
        'total_invoices': orders_qs.count(),
        'total_amount':   total_amount,
        'total_paid':     total_paid,
        'total_due':      total_due,
    }

    # ── Pagination ────────────────────────────────────────────────────────
    paginator = Paginator(orders_qs, 20)
    invoices  = paginator.get_page(request.GET.get('page'))

    # Build query string for pagination links (exclude 'page')
    params = request.GET.copy()
    params.pop('page', None)
    query_string = params.urlencode()

    return render(request, 'admin/admin_invoice_report.html', {
        'invoices':        invoices,
        'kpis':            kpis,
        'day_filter':      day_filter,
        'start_date':      start_date,
        'end_date':        end_date,
        'payment_status':  payment_status,
        'order_type':      order_type,
        'q':               q,
        'query_string':    query_string,
    })

@login_required(login_url='admin_login')
def admin_customer_report(request):
    today = timezone.now().date()

    # ── GET params ────────────────────────────────────────────────────────
    day_filter   = request.GET.get('day_filter',  '').strip()
    start_date   = request.GET.get('start_date',  '').strip()
    end_date     = request.GET.get('end_date',    '').strip()
    store_filter = request.GET.get('store',       '').strip()
    search       = request.GET.get('search',      '').strip()

    # ── Base queryset ─────────────────────────────────────────────────────
    customers = (
        Customer_db.objects
        .select_related('store')
        .annotate(
            order_count = Count('orders', distinct=True),
            total_spent = Sum('orders__total_amount'),
            balance_due = Sum('orders__total_amount') - Sum('orders__advance_amount'),
        )
        .order_by('-created_at')
    )

    # ── Quick date filter ─────────────────────────────────────────────────
    if day_filter == 'today':
        customers = customers.filter(created_at__date=today)
    elif day_filter == 'yesterday':
        customers = customers.filter(created_at__date=today - timedelta(days=1))
    elif day_filter == 'last_7_days':
        customers = customers.filter(created_at__date__gte=today - timedelta(days=7))
    elif day_filter == 'last_30_days':
        customers = customers.filter(created_at__date__gte=today - timedelta(days=30))

    # ── Custom date range ─────────────────────────────────────────────────
    if start_date:
        customers = customers.filter(created_at__date__gte=start_date)
    if end_date:
        customers = customers.filter(created_at__date__lte=end_date)

    # ── Store filter ──────────────────────────────────────────────────────
    if store_filter:
        customers = customers.filter(store__id=store_filter)

    # ── Search ────────────────────────────────────────────────────────────
    if search:
        customers = customers.filter(
            Q(customer_name__icontains=search) |
            Q(phone__icontains=search)         |
            Q(email__icontains=search)
        )

    # ── KPIs (from the FILTERED queryset) ─────────────────────────────────
    agg = customers.aggregate(
        total_revenue = Sum('total_spent'),
        total_orders  = Sum('order_count'),
    )
    total_customers = customers.count()
    total_revenue   = agg['total_revenue'] or Decimal('0')
    total_orders    = agg['total_orders']  or 0
    avg_spent       = (total_revenue / total_customers) if total_customers else Decimal('0')

    kpis = {
        'total_customers': total_customers,
        'total_orders':    total_orders,
        'total_revenue':   total_revenue,
        'avg_spent':       avg_spent,
    }

    # ── Pagination ────────────────────────────────────────────────────────
    paginator = Paginator(customers, 20)
    customers = paginator.get_page(request.GET.get('page'))

    stores = Store_db.objects.filter(is_active=True).order_by('store_name')

    return render(request, 'admin/admin_customer_report.html', {
        'customers':    customers,
        'kpis':         kpis,
        'stores':       stores,
        'day_filter':   day_filter,
        'start_date':   start_date,
        'end_date':     end_date,
        'store_filter': store_filter,
        'search':       search,
    })

@login_required(login_url='admin_login')
def admin_customer_due_report(request):
    today = timezone.now().date()

    # ── GET params ────────────────────────────────────────────────────────
    day_filter   = request.GET.get('day_filter',  '').strip()
    start_date   = request.GET.get('start_date',  '').strip()
    end_date     = request.GET.get('end_date',    '').strip()
    store_filter = request.GET.get('store',       '').strip()
    search       = request.GET.get('search',      '').strip()

    # ── Orders with dues: payment_status Pending or Advance ───────────────
    due_orders = ServiceOrder_db.objects.filter(
        payment_status__in=['Pending', 'Advance']
    )

    # ── Date filtering on the order's created_at ──────────────────────────
    if day_filter == 'today':
        due_orders = due_orders.filter(created_at__date=today)
    elif day_filter == 'yesterday':
        due_orders = due_orders.filter(created_at__date=today - timedelta(days=1))
    elif day_filter == 'last_7_days':
        due_orders = due_orders.filter(created_at__date__gte=today - timedelta(days=7))
    elif day_filter == 'last_30_days':
        due_orders = due_orders.filter(created_at__date__gte=today - timedelta(days=30))

    if start_date:
        due_orders = due_orders.filter(created_at__date__gte=start_date)
    if end_date:
        due_orders = due_orders.filter(created_at__date__lte=end_date)

    if store_filter:
        due_orders = due_orders.filter(store__id=store_filter)

    # ── Group by customer, annotate totals ────────────────────────────────
    # total_due = sum(total_amount - advance_amount) per customer
    # We also flag whether the customer has Pending and/or Advance orders.
    customer_dues = (
        due_orders
        .values(
            'customer',
            'customer__customer_name',   # pulled as customer_name below
            'customer__phone',
            'customer__email',
            'store__store_name',
        )
        .annotate(
            due_order_count = Count('id'),
            total_due       = Sum('total_amount') - Sum('advance_amount'),
            has_pending     = Count('id', filter=Q(payment_status='Pending')),
            has_advance     = Count('id', filter=Q(payment_status='Advance')),
        )
        .filter(total_due__gt=0)        # exclude edge cases where due rounds to 0
        .order_by('-total_due')
    )

    # Rename annotated fields to friendly names for the template
    # (values() uses __ notation; we remap with a list comprehension)
    rows = []
    for row in customer_dues:
        rows.append({
            'customer_name':   row['customer__customer_name'],
            'phone':           row['customer__phone'],
            'email':           row['customer__email'],
            'store__store_name': row['store__store_name'],
            'due_order_count': row['due_order_count'],
            'total_due':       row['total_due'] or Decimal('0'),
            'has_pending':     row['has_pending'] > 0,
            'has_advance':     row['has_advance'] > 0,
        })

    # ── Search (post-annotation, in Python) ───────────────────────────────
    if search:
        s = search.lower()
        rows = [
            r for r in rows
            if s in r['customer_name'].lower()
            or s in (r['phone'] or '')
        ]

    # ── KPIs ──────────────────────────────────────────────────────────────
    total_customers    = Customer_db.objects.count()
    customers_with_dues = len(rows)
    total_due_amount   = sum(r['total_due'] for r in rows)
    pending_orders     = due_orders.filter(payment_status='Pending').count()

    kpis = {
        'total_customers':    total_customers,
        'customers_with_dues': customers_with_dues,
        'total_due_amount':   total_due_amount,
        'pending_orders':     pending_orders,
    }

    # ── Pagination ────────────────────────────────────────────────────────
    paginator = Paginator(rows, 20)
    page_obj  = paginator.get_page(request.GET.get('page'))

    stores = Store_db.objects.filter(is_active=True).order_by('store_name')

    return render(request, 'admin/admin_customer_due_report.html', {
        'page_obj':    page_obj,
        'kpis':        kpis,
        'stores':      stores,
        'day_filter':  day_filter,
        'start_date':  start_date,
        'end_date':    end_date,
        'store_filter': store_filter,
        'search':      search,
    })


@login_required(login_url='admin_login')
def admin_income_report(request):
    today = timezone.now().date()

    # ── GET params ────────────────────────────────────────────────────────
    quick_filter   = request.GET.get('quick_filter', '').strip()
    start_date_raw = request.GET.get('start_date', '').strip()
    end_date_raw   = request.GET.get('end_date', '').strip()
    payment_method = request.GET.get('payment_method', '').strip()
    order_type     = request.GET.get('order_type', '').strip()   # 'store' | 'collection_point'
    store_filter   = request.GET.get('store', '').strip()
    search         = request.GET.get('search', '').strip()

    # ── Base queryset: all actual payment transactions ────────────────────
    txns = (
        PaymentTransaction_db.objects
        .select_related(
            'order',
            'order__customer',
            'order__store',
            'order__collection_point',
        )
        .order_by('-created_at')
    )

    # ── Quick filter → derive start/end dates ─────────────────────────────
    derived_start = None
    derived_end   = today

    if quick_filter == 'today':
        derived_start = today
    elif quick_filter == 'this_week':
        derived_start = today - timedelta(days=today.weekday())   # Monday
    elif quick_filter == 'this_month':
        derived_start = today.replace(day=1)
    elif quick_filter == 'this_year':
        derived_start = today.replace(month=1, day=1)

    if derived_start:
        txns = txns.filter(
            created_at__date__gte=derived_start,
            created_at__date__lte=derived_end,
        )

    # ── Manual date range (overrides quick filter) ────────────────────────
    if start_date_raw:
        txns = txns.filter(created_at__date__gte=start_date_raw)
    if end_date_raw:
        txns = txns.filter(created_at__date__lte=end_date_raw)

    # ── Other filters ─────────────────────────────────────────────────────
    if payment_method:
        txns = txns.filter(payment_method=payment_method)

    if order_type == 'store':
        txns = txns.filter(order__collection_point__isnull=True)
    elif order_type == 'collection_point':
        txns = txns.filter(order__collection_point__isnull=False)

    if store_filter:
        txns = txns.filter(order__store__id=store_filter)

    if search:
        txns = txns.filter(
            Q(order__order_id__icontains=search)             |
            Q(order__customer__customer_name__icontains=search) |
            Q(order__customer__phone__icontains=search)      |
            Q(paid_by__icontains=search)
        )

    # ── KPIs ──────────────────────────────────────────────────────────────
    total_income    = txns.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    total_records   = txns.count()

    cash_income = txns.filter(payment_method='cash').aggregate(t=Sum('amount'))['t'] or Decimal('0')
    upi_income  = txns.filter(payment_method='upi').aggregate(t=Sum('amount'))['t']  or Decimal('0')

    store_income = txns.filter(
        order__collection_point__isnull=True
    ).aggregate(t=Sum('amount'))['t'] or Decimal('0')

    cp_income = txns.filter(
        order__collection_point__isnull=False
    ).aggregate(t=Sum('amount'))['t'] or Decimal('0')

    kpis = {
        'total_income':  total_income,
        'total_records': total_records,
        'cash_income':   cash_income,
        'upi_income':    upi_income,
        'store_income':  store_income,
        'cp_income':     cp_income,
    }

    # ── Pagination ────────────────────────────────────────────────────────
    paginator = Paginator(txns, 20)
    page_obj  = paginator.get_page(request.GET.get('page'))

    # Build query string without 'page' for pagination links
    params = request.GET.copy()
    params.pop('page', None)
    query_string = params.urlencode()

    stores = Store_db.objects.filter(is_active=True).order_by('store_name')

    return render(request, 'admin/admin_income_report.html', {
        'page_obj':      page_obj,
        'kpis':          kpis,
        'quick_filter':  quick_filter,
        'start_date':    start_date_raw,
        'end_date':      end_date_raw,
        'payment_method': payment_method,
        'order_type':    order_type,
        'store_filter':  store_filter,
        'search':        search,
        'query_string':  query_string,
        'stores':        stores,
    })

@login_required(login_url='admin_login')
def admin_annual_report(request):
    today        = timezone.now().date()
    current_year = today.year

    # ── Year selector ─────────────────────────────────────────────────────
    # Build a list of years that actually have transactions + current year
    txn_years = (
        PaymentTransaction_db.objects
        .dates('created_at', 'year')
        .values_list('created_at__year', flat=True)
        .distinct()
    )
    years = sorted(set(list(txn_years) + [current_year]), reverse=True)

    # ── Quick filter ──────────────────────────────────────────────────────
    quick_filter = request.GET.get('quick_filter', '').strip()
    if quick_filter == 'last_year':
        selected_year = current_year - 1
    else:
        # Explicit year param wins; default to current year
        try:
            selected_year = int(request.GET.get('year', current_year))
        except (ValueError, TypeError):
            selected_year = current_year

    MONTH_NAMES = [
        'January', 'February', 'March', 'April',
        'May', 'June', 'July', 'August',
        'September', 'October', 'November', 'December',
    ]

    # ── Build per-month rows ──────────────────────────────────────────────
    # Aggregate all transactions grouped by month number for the selected year
    monthly_raw = (
        PaymentTransaction_db.objects
        .filter(created_at__year=selected_year)
        .values('created_at__month')
        .annotate(income=Sum('amount'))
        .order_by('created_at__month')
    )

    # Map month_number → income amount
    monthly_map = {row['created_at__month']: row['income'] or Decimal('0')
                   for row in monthly_raw}

    months = []
    for i, name in enumerate(MONTH_NAMES, start=1):
        income = monthly_map.get(i, Decimal('0'))
        months.append({
            'name':   name,
            'income': income,
        })

    total_income = sum(m['income'] for m in months)

    # ── Month-over-month growth for best/worst labels ─────────────────────
    best_month  = max(months, key=lambda m: m['income']) if months else None
    worst_month = min(
        [m for m in months if m['income'] > 0],
        key=lambda m: m['income'],
        default=None
    )

    return render(request, 'admin/admin_annual_report.html', {
        'months':        months,
        'total_income':  total_income,
        'years':         years,
        'selected_year': selected_year,
        'quick_filter':  quick_filter,
        'best_month':    best_month,
        'worst_month':   worst_month,
    })


# ─────────────────────────────────────────────
# LIST  — /admin/reviews/
# ─────────────────────────────────────────────
@login_required(login_url='admin_login')
def customer_review(request):
    status = request.GET.get('status', 'all')
    search = request.GET.get('search', '').strip()
    rating = request.GET.get('rating', '').strip()

    qs = ServiceOrderReview_db.objects.select_related(
        'customer', 'order', 'order_item__service'
    ).order_by('-created_at')

    # ── Tab filter ────────────────────────────────────────────────────────
    if status == 'pending':
        qs = qs.filter(status='pending')
    elif status == 'active':
        qs = qs.filter(status='active')
    elif status == 'hidden':
        qs = qs.filter(status='hidden')
    elif status == 'top':
        qs = qs.filter(rating__gte=4, status='active')
    # else: 'all' — no filter

    # ── Search ────────────────────────────────────────────────────────────
    if search:
        qs = qs.filter(
            Q(customer__customer_name__icontains=search) |
            Q(order__order_id__icontains=search)         |
            Q(order__product_type__icontains=search)     |
            Q(review_text__icontains=search)
        )

    # ── Rating filter ─────────────────────────────────────────────────────
    if rating and rating.isdigit():
        qs = qs.filter(rating=int(rating))

    # ── Tab counts (always from full dataset) ─────────────────────────────
    all_qs = ServiceOrderReview_db.objects.all()
    total_count   = all_qs.count()
    pending_count = all_qs.filter(status='pending').count()
    active_count  = all_qs.filter(status='active').count()
    hidden_count  = all_qs.filter(status='hidden').count()
    top_count     = all_qs.filter(rating__gte=4, status='active').count()

    return render(request, 'admin/admin_reviews.html', {
        'reviews':       qs,
        'status':        status,
        'search':        search,
        'rating':        rating,
        'total_count':   total_count,
        'pending_count': pending_count,
        'active_count':  active_count,
        'hidden_count':  hidden_count,
        'top_count':     top_count,
    })


# ─────────────────────────────────────────────
# DETAIL  — /admin/reviews/detail/?review_id=<id>
# ─────────────────────────────────────────────
@login_required(login_url='admin_login')
def customer_review_view(request):
    review_id = request.GET.get('review_id')
    review    = get_object_or_404(
        ServiceOrderReview_db.objects.select_related(
            'customer', 'order', 'order_item__service'
        ),
        id=review_id
    )
    customer = review.customer

    # All reviews by this customer
    all_reviews = ServiceOrderReview_db.objects.filter(
        customer=customer
    ).select_related('order', 'order_item__service').order_by('-created_at')

    # All orders by this customer
    all_orders = ServiceOrder_db.objects.filter(
        customer=customer
    ).order_by('-created_at')

    return render(request, 'admin/admin_review_detail.html', {
        'review':      review,
        'customer':    customer,
        'all_reviews': all_reviews,
        'all_orders':  all_orders,
    })


# ─────────────────────────────────────────────
# APPROVE  — POST /admin/reviews/<id>/approve/
# ─────────────────────────────────────────────
@login_required(login_url='admin_login')
@require_POST
def approve_review(request, review_id):
    review        = get_object_or_404(ServiceOrderReview_db, id=review_id)
    review.status = 'active'
    review.save()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True, 'status': 'active'})
    return redirect('customer_review')


# ─────────────────────────────────────────────
# REJECT  — POST /admin/reviews/<id>/reject/
# ─────────────────────────────────────────────
@login_required(login_url='admin_login')
@require_POST
def reject_review(request, review_id):
    review        = get_object_or_404(ServiceOrderReview_db, id=review_id)
    review.status = 'hidden'
    review.save()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True, 'status': 'hidden'})
    return redirect('customer_review')


# ─────────────────────────────────────────────
# DELETE  — POST /admin/reviews/<id>/delete/
# ─────────────────────────────────────────────
@login_required(login_url='admin_login')
@require_POST
def delete_review(request, review_id):
    review = get_object_or_404(ServiceOrderReview_db, id=review_id)
    review.delete()
    return redirect('customer_review')

from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages as django_messages

@login_required(login_url='admin_login')
def admin_support_messages(request):
    status_filter = request.GET.get('status', '').strip()

    qs = SupportMessage_db.objects.all()
    if status_filter:
        qs = qs.filter(status=status_filter)

    # Counts (always from full dataset)
    total_count       = SupportMessage_db.objects.count()
    new_count         = SupportMessage_db.objects.filter(status='new').count()
    in_progress_count = SupportMessage_db.objects.filter(status='in_progress').count()
    resolved_count    = SupportMessage_db.objects.filter(status='resolved').count()

    # Pass SweetAlert success message if redirected after an action
    saved_message = request.session.pop('saved_message', None)

    return render(request, 'admin/admin_support_messages.html', {
        'messages':          qs,
        'status_filter':     status_filter,
        'total_count':       total_count,
        'new_count':         new_count,
        'in_progress_count': in_progress_count,
        'resolved_count':    resolved_count,
        'saved_message':     saved_message,
    })


@login_required(login_url='admin_login')
@require_POST
def support_update_status(request):
    message_id = request.POST.get('message_id')
    status     = request.POST.get('status')

    valid_statuses = ['new', 'in_progress', 'resolved']
    if status not in valid_statuses:
        django_messages.error(request, 'Invalid status.')
        return redirect('admin_support_messages')

    msg = get_object_or_404(SupportMessage_db, id=message_id)
    msg.status = status
    msg.save()

    label_map = {'new': 'New', 'in_progress': 'In Progress', 'resolved': 'Resolved'}
    request.session['saved_message'] = f'Status updated to "{label_map[status]}" for {msg.name}.'
    return redirect('admin_support_messages')


@login_required(login_url='admin_login')
@require_POST
def support_delete_message(request):
    message_id = request.POST.get('message_id')
    msg = get_object_or_404(SupportMessage_db, id=message_id)
    name = msg.name
    msg.delete()
    request.session['saved_message'] = f'Message from "{name}" deleted.'
    return redirect('admin_support_messages')

@login_required(login_url='admin_login')
def admin_enquiries(request):
    status_filter = request.GET.get('status', '').strip()

    qs = ContactEnquiry_db.objects.all()
    if status_filter:
        qs = qs.filter(status=status_filter)

    total_count       = ContactEnquiry_db.objects.count()
    new_count         = ContactEnquiry_db.objects.filter(status='new').count()
    in_progress_count = ContactEnquiry_db.objects.filter(status='in_progress').count()
    resolved_count    = ContactEnquiry_db.objects.filter(status='resolved').count()

    saved_message = request.session.pop('saved_message', None)

    return render(request, 'admin/admin_enquiries.html', {
        'enquiries':         qs,
        'status_filter':     status_filter,
        'total_count':       total_count,
        'new_count':         new_count,
        'in_progress_count': in_progress_count,
        'resolved_count':    resolved_count,
        'saved_message':     saved_message,
    })


@login_required(login_url='admin_login')
@require_POST
def enquiry_update_status(request):
    enquiry_id = request.POST.get('enquiry_id')
    status     = request.POST.get('status')

    valid = ['new', 'in_progress', 'resolved']
    if status not in valid:
        return redirect('admin_enquiries')

    enq = get_object_or_404(ContactEnquiry_db, id=enquiry_id)
    enq.status = status
    enq.save()

    label_map = {'new': 'New', 'in_progress': 'In Progress', 'resolved': 'Resolved'}
    request.session['saved_message'] = f'Status updated to "{label_map[status]}" for {enq.name}.'
    return redirect('admin_enquiries')


@login_required(login_url='admin_login')
@require_POST
def enquiry_delete(request):
    enq = get_object_or_404(ContactEnquiry_db, id=request.POST.get('enquiry_id'))
    name = enq.name
    enq.delete()
    request.session['saved_message'] = f'Enquiry from "{name}" deleted.'
    return redirect('admin_enquiries')


def admin_order_detail(request, pk):
    order = get_object_or_404(
        ServiceOrder_db.objects.select_related(
            'customer',
            'service',
            'service__category',
            'store',
            'collection_point',
            'scanner',
        ).prefetch_related(
            'items__service__category',
            'media',
            'transactions',
            'status_logs',
            'sc_status_updates',
            'refunds',
        ),
        pk=pk,
    )

    # ── Handle POST: status update ────────────────────────────────────────
    if request.method == 'POST':
        new_order_status   = request.POST.get('order_status', '').strip()
        new_payment_status = request.POST.get('payment_status', '').strip()
        note               = request.POST.get('note', '').strip() or None

        valid_order_statuses   = [c[0] for c in ServiceOrder_db.STATUS_CHOICES]
        valid_payment_statuses = [c[0] for c in ServiceOrder_db.PAYMENT_STATUS_CHOICES]

        if new_order_status not in valid_order_statuses:
            messages.error(request, 'Invalid order status.')
            return redirect('admin_order_detail', pk=pk)

        if new_payment_status not in valid_payment_statuses:
            messages.error(request, 'Invalid payment status.')
            return redirect('admin_order_detail', pk=pk)

        order.order_status   = new_order_status
        order.payment_status = new_payment_status
        order.save()

        OrderStatusLog_db.objects.create(
            order          = order,
            order_status   = new_order_status,
            payment_status = new_payment_status,
            note           = note,
            updated_by     = request.session.get('manager_name', 'Admin'),
        )

        messages.success(request, f'Order #{order.order_id} status updated successfully.')
        return redirect('admin_order_detail', pk=pk)

    # ── Service items & subtotal ──────────────────────────────────────────
    order_items = order.items.select_related('service__category').all()

    if order_items.exists():
        service_subtotal = sum(item.price for item in order_items)
    elif order.service:
        service_subtotal = order.total_amount
        order_items      = []
    else:
        service_subtotal = Decimal('0')
        order_items      = []

    # ── Payment totals ────────────────────────────────────────────────────
    total_paid  = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    balance_due = max(Decimal(str(order.total_amount)) - total_paid, Decimal('0'))

    # ── Refunds ───────────────────────────────────────────────────────────
    refunds = order.refunds.all()

    # ── Unified timeline (newest first) ───────────────────────────────────
    timeline_events = []

    for log in order.status_logs.all():
        timeline_events.append({
            'type':       'log',
            'created_at': log.created_at,
            'obj':        log,
        })

    for update in order.sc_status_updates.all():
        timeline_events.append({
            'type':       'sc',
            'created_at': update.created_at,
            'obj':        update,
        })

    timeline_events.sort(key=lambda x: x['created_at'], reverse=True)

    # ── Transactions ──────────────────────────────────────────────────────
    transactions = order.transactions.order_by('transaction_no')

    return render(request, 'admin/admin_order_detail.html', {
        'order':            order,
        'order_items':      order_items,
        'service_subtotal': service_subtotal,
        'total_paid':       total_paid,
        'balance_due':      balance_due,
        'refunds':          refunds,
        'transactions':     transactions,
        'timeline_events':  timeline_events,
    })


def process_refund(request, pk):
    if request.method != 'POST':
        return redirect('admin_order_detail', pk=pk)

    order = get_object_or_404(ServiceOrder_db, pk=pk)

    refund_amount_raw     = request.POST.get('refund_amount', '0')
    refund_payment_method = request.POST.get('refund_payment_method', 'cash')
    refund_note           = request.POST.get('refund_note', '').strip() or None

    try:
        refund_amount = Decimal(str(refund_amount_raw))
    except Exception:
        refund_amount = Decimal('0')

    if refund_amount <= 0:
        messages.error(request, 'Invalid refund amount.')
        return redirect('admin_order_detail', pk=pk)

    # ── Create refund record ──────────────────────────────────────────────
    OrderRefund_db.objects.create(
        order          = order,
        amount         = refund_amount,
        payment_method = refund_payment_method,
        refunded_by    = request.session.get('manager_name', 'Admin'),
        refunded_to    = order.customer.customer_name,
        note           = refund_note,
    )

    # ── Update order payment status ───────────────────────────────────────
    order.payment_status = 'Refunded'
    order.save()

    # ── Log in timeline ───────────────────────────────────────────────────
    method_display = refund_payment_method.replace('_', ' ').title()
    log_note = (
        f'Refund of ₹{refund_amount} processed via {method_display}.'
        + (f' Note: {refund_note}' if refund_note else '')
    )

    OrderStatusLog_db.objects.create(
        order          = order,
        order_status   = order.order_status,
        payment_status = 'Refunded',
        note           = log_note,
        updated_by     = request.session.get('manager_name', 'Admin'),
    )

    messages.success(
        request,
        f'Refund of ₹{refund_amount} processed successfully for order #{order.order_id}.'
    )
    return redirect('admin_order_detail', pk=pk)


def admin_update_order_status(request, pk):
    if request.method != 'POST':
        return redirect('admin_order_detail', pk=pk)

    order              = get_object_or_404(ServiceOrder_db, pk=pk)
    new_order_status   = request.POST.get('order_status', '').strip()
    new_payment_status = request.POST.get('payment_status', '').strip()
    note               = request.POST.get('note', '').strip() or None

    valid_order   = [c[0] for c in ServiceOrder_db.STATUS_CHOICES]
    valid_payment = [c[0] for c in ServiceOrder_db.PAYMENT_STATUS_CHOICES]

    if new_order_status not in valid_order or new_payment_status not in valid_payment:
        messages.error(request, 'Invalid status value.')
        return redirect('admin_order_detail', pk=pk)

    order.order_status   = new_order_status
    order.payment_status = new_payment_status
    order.save()

    OrderStatusLog_db.objects.create(
        order          = order,
        order_status   = new_order_status,
        payment_status = new_payment_status,
        note           = note,
        updated_by     = request.session.get('manager_name', 'Admin'),
    )

    messages.success(request, f'Order #{order.order_id} status updated successfully.')
    return redirect('admin_order_detail', pk=pk)