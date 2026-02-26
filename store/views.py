from functools import wraps
from django.shortcuts import render, redirect,get_object_or_404
from django.contrib import messages
from app.models import *
from django.db.models import Q, Sum, Count, Max
from django.core.paginator import Paginator
from django.utils import timezone
from datetime import timedelta
from django.db.models.functions import Coalesce
from decimal import Decimal
from django.http import JsonResponse
import razorpay
import json
import hmac
import hashlib
from django.conf import settings


razorpay_client = razorpay.Client(
    auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
)

# ─────────────────────────────────────────────
# LOGIN REQUIRED DECORATOR
# ─────────────────────────────────────────────
def store_login_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.session.get('store_id'):
            return redirect('store_login')
        return view_func(request, *args, **kwargs)
    return wrapper


# ─────────────────────────────────────────────
# AUTH
# ─────────────────────────────────────────────
def store_login(request):
    if request.session.get('store_id'):
        return redirect('store_home')

    if request.method == 'POST':
        username    = request.POST.get('username', '').strip()
        password    = request.POST.get('password', '').strip()
        remember_me = request.POST.get('remember_me')

        try:
            store = Store_db.objects.get(username=username, is_active=True)
        except Store_db.DoesNotExist:
            return render(request, 'store/store_login.html', {'error': 'Invalid username or password.'})

        if store.password != password:
            return render(request, 'store/store_login.html', {'error': 'Invalid username or password.'})

        if store.status == 'inactive':
            return render(request, 'store/store_login.html', {'error': 'Your account is inactive. Contact support.'})

        request.session['store_id']       = store.id
        request.session['store_username'] = store.username
        request.session['store_name']     = store.store_name
        request.session['store_code']     = store.store_code
        request.session['owner_name']     = store.owner_full_name

        if remember_me:
            request.session.set_expiry(60 * 60 * 24 * 30)
        else:
            request.session.set_expiry(0)

        return redirect('store_home')

    return render(request, 'store/store_login.html')


def store_logout(request):
    request.session.flush()
    messages.success(request, 'You have been logged out.')
    return redirect('store_login')


# ─────────────────────────────────────────────
# MANAGEMENT
# ─────────────────────────────────────────────
@store_login_required
def store_home(request):
    context = {
        'total_orders':    0,
        'pending_orders':  0,
        'total_customers': 0,
        'total_revenue':   '0.00',
        'recent_orders':   [],
    }
    return render(request, 'store/store_home.html', context)


@store_login_required
def store_analytics(request):
    return render(request, 'store/store_analytics.html')


@store_login_required
def store_products(request):
    return render(request, 'store/store_products.html')


@store_login_required
def customer_lookup(request):
    """
    AJAX endpoint: GET /store/customer-lookup/?phone=9876543210
    Returns JSON with customer details if found in this store.
    """
    store_id = request.session.get('store_id')
    phone    = request.GET.get('phone', '').strip()

    if not phone or len(phone) != 10:
        return JsonResponse({'found': False})

    try:
        store    = Store_db.objects.get(id=store_id)
        customer = Customer_db.objects.get(store=store, phone=phone)
        return JsonResponse({
            'found':         True,
            'customer_name': customer.customer_name,
            'phone':         customer.phone,
            'email':         customer.email or '',
            'address':       customer.address or '',
        })
    except Customer_db.DoesNotExist:
        return JsonResponse({'found': False})


# ─────────────────────────────────────────────
# ORDER FORM (Create) — multi-service
# ─────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────────────
# REPLACE the two scan views in store/views.py with these
# ─────────────────────────────────────────────────────────────────────────────

@store_login_required
def store_scan(request):
    """Dedicated QR scan page."""
    return render(request, 'store/store_scan.html')


@store_login_required
def store_scan_lookup(request):
    """
    AJAX lookup called by the scan page.
    GET /store/scan/lookup/?barcode=TAG-001
         or ?barcode=http://localhost:8000/qr?barcode=TAG-001

    QR scanners send the FULL URL that's encoded in the QR image.
    We extract just the barcode value from it regardless.

    Responses:
        { status: 'found',     order_id, redirect_url }   → order exists → go edit
        { status: 'no_order',  redirect_url }              → scanner ok but no order → new order form
        { status: 'not_found' }                            → barcode unknown
    """
    from urllib.parse import urlparse, parse_qs

    raw = request.GET.get('barcode', '').strip()

    if not raw:
        return JsonResponse({'status': 'not_found'})

    # ── Extract the barcode value whether it's a full URL or plain label ──────
    # Case 1: full URL  →  http://localhost:8000/qr?barcode=TAG-001
    # Case 2: plain     →  TAG-001
    if raw.startswith('http://') or raw.startswith('https://'):
        try:
            parsed = urlparse(raw)
            params = parse_qs(parsed.query)
            barcode = params.get('barcode', [None])[0]
            if not barcode:
                return JsonResponse({'status': 'not_found'})
        except Exception:
            return JsonResponse({'status': 'not_found'})
    else:
        barcode = raw

    barcode = barcode.strip()

    # ── Look up the scanner ───────────────────────────────────────────────────
    try:
        scanner = Scanner_db.objects.select_related('current_order').get(
            scanner_label=barcode
        )
    except Scanner_db.DoesNotExist:
        return JsonResponse({'status': 'not_found'})

    # ── Scanner found — does it have a linked order? ──────────────────────────
    if scanner.current_order:
        order = scanner.current_order
        return JsonResponse({
            'status':       'found',
            'order_id':     order.order_id,
            'redirect_url': f'/store/orders/{order.order_id}/edit/',
        })

    # ── No order linked yet → open new order form ─────────────────────────────
    return JsonResponse({
        'status':       'no_order',
        'redirect_url': f'/store/order/new/?scanner={barcode}',
    })


# ─────────────────────────────────────────────
# SALES
# ─────────────────────────────────────────────
@store_login_required
def all_orders(request):
    from django.db.models import Q, Sum
    from django.core.paginator import Paginator

    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    active_status = request.GET.get('status', 'all')
    query         = request.GET.get('q', '').strip()
    from_date     = request.GET.get('from_date', '')
    to_date       = request.GET.get('to_date', '')

    orders = ServiceOrder_db.objects.filter(store=store).select_related('customer', 'service').order_by('-created_at')

    if active_status != 'all':
        orders = orders.filter(order_status=active_status)

    if query:
        orders = orders.filter(
            Q(order_id__icontains=query) |
            Q(customer__customer_name__icontains=query) |
            Q(customer__phone__icontains=query)
        )

    if from_date:
        orders = orders.filter(created_at__date__gte=from_date)

    if to_date:
        orders = orders.filter(created_at__date__lte=to_date)

    all_store_orders = ServiceOrder_db.objects.filter(store=store)
    total_revenue    = all_store_orders.aggregate(total=Sum('total_amount'))['total'] or 0
    total_orders     = all_store_orders.count()
    pending_count    = all_store_orders.filter(order_status='Pending').count()
    delivered_count  = all_store_orders.filter(order_status='Delivered').count()

    paginator   = Paginator(orders, 15)
    page_number = request.GET.get('page')
    orders      = paginator.get_page(page_number)

    return render(request, 'store/store_all_orders.html', {
        'orders':          orders,
        'active_status':   active_status,
        'query':           query,
        'from_date':       from_date,
        'to_date':         to_date,
        'total_revenue':   total_revenue,
        'total_orders':    total_orders,
        'pending_count':   pending_count,
        'delivered_count': delivered_count,
    })


@store_login_required
def store_orderss(request):
    from django.db.models import Q, Sum
    from django.core.paginator import Paginator

    store_id = request.session.get("store_id")
    store    = Store_db.objects.get(id=store_id)

    active_status = request.GET.get("status", "all")
    query         = request.GET.get("q", "").strip()
    from_date     = request.GET.get("from_date", "")
    to_date       = request.GET.get("to_date", "")

    orders = ServiceOrder_db.objects.filter(
        store=store, order_type="store"
    ).select_related("customer", "service", "service__category").order_by("-created_at")

    if active_status != "all":
        orders = orders.filter(order_status=active_status)

    if query:
        orders = orders.filter(
            Q(order_id__icontains=query) |
            Q(customer__customer_name__icontains=query) |
            Q(customer__phone__icontains=query)
        )

    if from_date:
        orders = orders.filter(created_at__date__gte=from_date)

    if to_date:
        orders = orders.filter(created_at__date__lte=to_date)

    base_qs         = ServiceOrder_db.objects.filter(store=store, order_type="store")
    total_revenue   = base_qs.aggregate(total=Sum("total_amount"))["total"] or 0
    total_orders    = base_qs.count()
    pending_count   = base_qs.filter(order_status="Pending").count()
    delivered_count = base_qs.filter(order_status="Delivered").count()

    paginator   = Paginator(orders, 15)
    page_number = request.GET.get("page")
    orders      = paginator.get_page(page_number)

    return render(request, "store/store_orders.html", {
        "orders":          orders,
        "active_status":   active_status,
        "query":           query,
        "from_date":       from_date,
        "to_date":         to_date,
        "total_revenue":   total_revenue,
        "total_orders":    total_orders,
        "pending_count":   pending_count,
        "delivered_count": delivered_count,
    })


@store_login_required
def store_order_detail(request, order_id):
    store_id = request.session.get("store_id")
    store    = Store_db.objects.get(id=store_id)
    order    = ServiceOrder_db.objects.select_related(
        "customer",
        "service",
        "service__category",
    ).prefetch_related(
        "items__service",
        "items__service__category",
        "media",
    ).get(order_id=order_id, store=store)

    return render(request, "store/store_order_detail.html", {"order": order})

@store_login_required
def store_update_order_status(request, order_id):
    if request.method == "POST":
        store_id = request.session.get("store_id")
        store    = Store_db.objects.get(id=store_id)
        order    = ServiceOrder_db.objects.get(order_id=order_id, store=store)
        new_status = request.POST.get("status")
        valid = ["Pending", "Processing", "Ready", "Delivered", "Cancelled"]
        if new_status in valid:
            order.order_status = new_status
            order.save()
            messages.success(request, f"Order {order.order_id} marked as {new_status}.")
        else:
            messages.error(request, "Invalid status.")
    return redirect("store_order_detail", order_id=order_id)


# ─────────────────────────────────────────────
# EDIT ORDER — multi-service
# ─────────────────────────────────────────────
@store_login_required
def store_edit_order(request, order_id):
    store_id   = request.session.get('store_id')
    store      = Store_db.objects.get(id=store_id)
    order      = ServiceOrder_db.objects.select_related(
        'customer', 'service', 'service__category'
    ).prefetch_related(
        'items__service', 'media'
    ).get(order_id=order_id, store=store)

    services   = Service_db.objects.filter(status=True).select_related('category')
    categories = Category_db.objects.filter(status='active').order_by('category_name')

    # Current service IDs — fall back to legacy field if no items yet
    current_service_ids = list(order.items.values_list('service_id', flat=True))
    if not current_service_ids and order.service_id:
        current_service_ids = [order.service_id]

    if request.method == 'POST':

        # ── Customer fields ──────────────────────────────────────
        customer_name = request.POST.get('customer_name', '').strip()
        phone         = request.POST.get('phone', '').strip()
        email         = request.POST.get('email', '').strip() or None
        address       = request.POST.get('address', '').strip() or None

        # ── Product fields ───────────────────────────────────────
        product_type      = request.POST.get('product_type', '').strip()
        product_brand     = request.POST.get('product_brand', '').strip() or None
        product_model     = request.POST.get('product_model', '').strip() or None
        product_color     = request.POST.get('product_color', '').strip() or None
        product_condition = request.POST.get('product_condition', '').strip() or None

        # ── Service fields ───────────────────────────────────────
        service_ids          = request.POST.getlist('service_id')
        special_instructions = request.POST.get('special_instructions', '').strip() or None

        # ── Date fields ──────────────────────────────────────────
        pickup_date   = request.POST.get('pickup_date') or None
        delivery_date = request.POST.get('delivery_date') or None

        # ── Delivery fields ──────────────────────────────────────
        delivery_type    = request.POST.get('delivery_type', 'store')
        delivery_city    = request.POST.get('delivery_city', '').strip() or None
        delivery_address = request.POST.get('delivery_address', '').strip() or None

        try:
            delivery_charge = round(float(request.POST.get('delivery_charge', '0') or '0'), 2)
        except ValueError:
            delivery_charge = 0.00

        # ── Media ────────────────────────────────────────────────
        uploaded_files   = request.FILES.getlist('product_media')
        delete_media_ids = request.POST.getlist('delete_media')

        # ── Validation ───────────────────────────────────────────
        errors = []

        if not customer_name:
            errors.append('Customer name is required.')

        if not phone or len(phone) != 10 or not phone.isdigit():
            errors.append('A valid 10-digit phone number is required.')

        if email:
            import re
            if not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]+$', email):
                errors.append('Please enter a valid email address.')

        if not product_type:
            errors.append('Product category is required.')

        if not service_ids:
            errors.append('Please select at least one service.')

        if not delivery_city:
            errors.append('City is required.')

        if delivery_type == 'home' and not delivery_address:
            errors.append('Delivery address is required for home delivery.')

        # Validate uploaded media files
        allowed_image_types = ['image/jpeg', 'image/png', 'image/webp']
        allowed_video_types = ['video/mp4', 'video/quicktime', 'video/x-msvideo']

        for f in uploaded_files:
            if f.content_type in allowed_image_types:
                if f.size > 10 * 1024 * 1024:
                    errors.append(f'Image "{f.name}" exceeds the 10 MB limit.')
            elif f.content_type in allowed_video_types:
                if f.size > 100 * 1024 * 1024:
                    errors.append(f'Video "{f.name}" exceeds the 100 MB limit.')
            else:
                errors.append(f'"{f.name}" is not a supported file type (JPG, PNG, WEBP, MP4, MOV, AVI).')

        if errors:
            for err in errors:
                messages.error(request, err)
            return render(request, 'store/store_edit_order.html', {
                'order':                order,
                'services':             services,
                'categories':           categories,
                'selected_service_ids': [int(i) for i in service_ids],
            })

        # ── Fetch services ────────────────────────────────────────
        selected_services = Service_db.objects.filter(id__in=service_ids)
        if not selected_services.exists():
            messages.error(request, 'Selected services are invalid.')
            return render(request, 'store/store_edit_order.html', {
                'order':                order,
                'services':             services,
                'categories':           categories,
                'selected_service_ids': current_service_ids,
            })

        # ── Update customer ──────────────────────────────────────
        customer = order.customer

        if customer.phone != phone:
            existing = Customer_db.objects.filter(
                store=store, phone=phone
            ).exclude(id=customer.id).first()
            if existing:
                order.customer = existing
                customer = existing
            else:
                customer.phone = phone

        customer.customer_name = customer_name
        if email:
            customer.email = email
        if address:
            customer.address = address
        customer.save()

        # ── Calculate total ──────────────────────────────────────
        service_total = sum(float(s.service_price) for s in selected_services)
        total_amount  = service_total + delivery_charge

        # ── Update order fields ──────────────────────────────────
        order.customer             = customer
        order.product_type         = product_type
        order.product_brand        = product_brand
        order.product_model        = product_model
        order.product_color        = product_color
        order.product_condition    = product_condition
        order.service              = selected_services.first()  # legacy field
        order.special_instructions = special_instructions
        order.total_amount         = total_amount
        order.pickup_date          = pickup_date
        order.delivery_date        = delivery_date
        order.delivery_type        = delivery_type
        order.delivery_city        = delivery_city
        order.delivery_address     = delivery_address
        order.delivery_charge      = delivery_charge
        order.save()

        # ── Replace order items ───────────────────────────────────
        order.items.all().delete()
        for svc in selected_services:
            ServiceOrderItem_db.objects.create(
                order   = order,
                service = svc,
                price   = svc.service_price,
            )

        # ── Delete removed media ──────────────────────────────────
        if delete_media_ids:
            media_to_delete = ServiceOrderMedia_db.objects.filter(
                id__in=delete_media_ids, order=order
            )
            for media in media_to_delete:
                if media.file:
                    import os
                    if os.path.isfile(media.file.path):
                        os.remove(media.file.path)
            media_to_delete.delete()

        # ── Save new uploads ──────────────────────────────────────
        for f in uploaded_files:
            media_type = 'photo' if f.content_type in allowed_image_types else 'video'
            ServiceOrderMedia_db.objects.create(
                order      = order,
                file       = f,
                media_type = media_type,
            )

        messages.success(request, f'Order {order.order_id} updated successfully.')
        return redirect('store_order_detail', order_id=order.order_id)

    # ── GET ──────────────────────────────────────────────────────
    return render(request, 'store/store_edit_order.html', {
        'order':                order,
        'services':             services,
        'categories':           categories,
        'selected_service_ids': current_service_ids,
    })


    # ─────────────────────────────────────────────
# CUSTOMER LIST
# ─────────────────────────────────────────────
@store_login_required
def store_customers(request):
    store_id   = request.session.get('store_id')
    store      = Store_db.objects.get(id=store_id)
    active_tab = request.GET.get('tab', 'all')
    query      = request.GET.get('q', '').strip()

    # Base queryset — annotate total spent and order count
    customers = Customer_db.objects.filter(store=store).annotate(
        actual_total_spent=Sum('orders__total_amount'),
        order_count=Count('orders'),
        last_seen=Max('orders__created_at'),
    ).order_by('-last_seen')

    # Tab filtering
    thirty_days_ago = timezone.now() - timedelta(days=30)
    if active_tab == 'new':
        customers = customers.filter(created_at__gte=thirty_days_ago)
    elif active_tab == 'returning':
        customers = customers.filter(order_count__gt=1)

    # Search
    if query:
        customers = customers.filter(
            Q(customer_name__icontains=query) |
            Q(email__icontains=query) |
            Q(phone__icontains=query) |
            Q(address__icontains=query)
        )

    # Stats for header cards
    total_customers    = Customer_db.objects.filter(store=store).count()
    new_this_month     = Customer_db.objects.filter(store=store, created_at__gte=thirty_days_ago).count()
    returning_count    = Customer_db.objects.filter(store=store).annotate(
        oc=Count('orders')
    ).filter(oc__gt=1).count()
    total_revenue      = ServiceOrder_db.objects.filter(store=store).aggregate(
        t=Sum('total_amount')
    )['t'] or 0

    paginator   = Paginator(customers, 15)
    page_number = request.GET.get('page')
    customers   = paginator.get_page(page_number)

    return render(request, 'store/store_customers.html', {
        'customers':        customers,
        'active_tab':       active_tab,
        'query':            query,
        'total_customers':  total_customers,
        'new_this_month':   new_this_month,
        'returning_count':  returning_count,
        'total_revenue':    total_revenue,
    })


# ─────────────────────────────────────────────
# CUSTOMER DETAIL
# ─────────────────────────────────────────────
@store_login_required
def store_customer_detail(request, customer_id):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)
    customer = get_object_or_404(Customer_db, id=customer_id, store=store)

    orders = ServiceOrder_db.objects.filter(
        store=store, customer=customer
    ).prefetch_related('items__service').order_by('-created_at')

    total_spent    = orders.aggregate(t=Sum('total_amount'))['t'] or 0
    total_orders   = orders.count()
    pending_orders = orders.filter(order_status='Pending').count()
    completed      = orders.filter(order_status='Delivered').count()

    paginator   = Paginator(orders, 10)
    page_number = request.GET.get('page')
    orders_page = paginator.get_page(page_number)

    return render(request, 'store/store_customer_detail.html', {
        'customer':      customer,
        'orders':        orders_page,
        'total_spent':   total_spent,
        'total_orders':  total_orders,
        'pending_orders': pending_orders,
        'completed':     completed,
    })

# ─────────────────────────────────────────────
# ORDER REPORT
# ─────────────────────────────────────────────
@store_login_required
def store_order_report(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    # ── Filters from GET ─────────────────────
    date_range     = request.GET.get('date_range', 'all')
    payment_status = request.GET.get('payment_status', '')
    order_status   = request.GET.get('order_status', '')
    start_date     = request.GET.get('start_date', '')
    end_date       = request.GET.get('end_date', '')
    search         = request.GET.get('search', '').strip()

    orders_qs = ServiceOrder_db.objects.filter(store=store).select_related(
        'customer', 'service'
    ).prefetch_related('items__service').order_by('-created_at')

    # ── Date filtering ────────────────────────
    today = timezone.now().date()

    if start_date or end_date:
        # Explicit date range overrides dropdown
        if start_date:
            orders_qs = orders_qs.filter(created_at__date__gte=start_date)
        if end_date:
            orders_qs = orders_qs.filter(created_at__date__lte=end_date)
    else:
        if date_range == 'today':
            orders_qs = orders_qs.filter(created_at__date=today)
        elif date_range == '7d':
            orders_qs = orders_qs.filter(created_at__date__gte=today - timedelta(days=7))
        elif date_range == '30d':
            orders_qs = orders_qs.filter(created_at__date__gte=today - timedelta(days=30))

    # ── Order status filter ───────────────────
    if order_status:
        orders_qs = orders_qs.filter(order_status=order_status)

    # ── Search ────────────────────────────────
    if search:
        orders_qs = orders_qs.filter(
            Q(order_id__icontains=search) |
            Q(customer__customer_name__icontains=search) |
            Q(customer__phone__icontains=search) |
            Q(product_type__icontains=search)
        )

    # ── Build order rows with payment info ────
    # Since we don't have a Payment model yet, we derive payment status
    # from order_status: Delivered = Paid, else Pending.
    # Replace this logic when you add a Payment model.
    order_rows = []
    for order in orders_qs:
        total      = float(order.total_amount or 0)
        # Simple derivation — swap for real payment data when available
        if order.order_status == 'Delivered':
            amount_paid = total
        elif order.order_status == 'Cancelled':
            amount_paid = 0.0
        else:
            amount_paid = 0.0

        balance_due = round(total - amount_paid, 2)

        # Derive payment label
        if balance_due <= 0 and total > 0:
            pay_label = 'Paid'
        elif amount_paid > 0:
            pay_label = 'Advance'
        else:
            pay_label = 'Pending'

        # Apply payment_status filter
        if payment_status and pay_label != payment_status:
            continue

        # Services summary
        items = order.items.all()
        if items:
            services_str = ', '.join(
                i.service.get_service_name_display() for i in items if i.service
            )
        elif order.service:
            services_str = order.service.get_service_name_display()
        else:
            services_str = '—'

        order_rows.append({
            'order_id':    order.order_id,
            'customer':    order.customer,
            'product_type': order.product_type,
            'services_str': services_str,
            'order_status': order.order_status,
            'pay_label':   pay_label,
            'total':       total,
            'amount_paid': amount_paid,
            'balance_due': balance_due,
            'date':        order.created_at,
            'delivery_type': order.delivery_type,
        })

    # ── KPIs (based on filtered rows) ────────
    total_revenue = sum(r['total'] for r in order_rows)
    total_paid    = sum(r['amount_paid'] for r in order_rows)
    total_balance = sum(r['balance_due'] for r in order_rows)
    total_orders  = len(order_rows)

    kpis = {
        'total_revenue': total_revenue,
        'total_paid':    total_paid,
        'total_balance': total_balance,
        'total_orders':  total_orders,
    }

    return render(request, 'store/store_order_report.html', {
        'orders':         order_rows,
        'kpis':           kpis,
        'date_range':     date_range,
        'payment_status': payment_status,
        'order_status':   order_status,
        'start_date':     start_date,
        'end_date':       end_date,
        'search':         search,
    })

@store_login_required
def store_customer_report(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    filter_type = request.GET.get('filter_type', 'top_spenders')
    search      = request.GET.get('search', '').strip()
    start_date  = request.GET.get('start_date', '')
    end_date    = request.GET.get('end_date', '')

    # ── Base queryset with annotations ──────────────────────────
    customers = Customer_db.objects.filter(store=store).annotate(
        total_spent  = Coalesce(Sum('orders__total_amount', filter=Q(orders__order_status='Delivered')), Decimal('0')),
        order_count  = Count('orders', distinct=True),
        last_seen    = Max('orders__created_at'),
    )

    # ── Date filter on orders ────────────────────────────────────
    if start_date:
        customers = customers.filter(orders__created_at__date__gte=start_date)
    if end_date:
        customers = customers.filter(orders__created_at__date__lte=end_date)

    # ── Search ───────────────────────────────────────────────────
    if search:
        customers = customers.filter(
            Q(customer_name__icontains=search) |
            Q(email__icontains=search)         |
            Q(phone__icontains=search)         |
            Q(address__icontains=search)
        )

    # ── Sorting ──────────────────────────────────────────────────
    if filter_type == 'most_ordered':
        customers = customers.order_by('-order_count', '-total_spent')
    elif filter_type == 'newest':
        customers = customers.order_by('-created_at')
    else:  # top_spenders (default)
        customers = customers.order_by('-total_spent', '-order_count')

    customers = customers.distinct()

    # ── KPIs ─────────────────────────────────────────────────────
    all_customers = Customer_db.objects.filter(store=store).annotate(
        total_spent = Coalesce(Sum('orders__total_amount', filter=Q(orders__order_status='Delivered')), Decimal('0')),
        order_count = Count('orders', distinct=True),
    )

    total_customers         = all_customers.count()
    total_revenue_all_time  = all_customers.aggregate(t=Sum('total_spent'))['t'] or Decimal('0')
    avg_spent_per_customer  = (total_revenue_all_time / total_customers) if total_customers else Decimal('0')

    # VIP = customers in top 20% by spend (or spent > avg)
    top_tier_customers = all_customers.filter(total_spent__gt=avg_spent_per_customer).count()

    kpis = {
        'total_customers':        total_customers,
        'total_revenue_all_time': total_revenue_all_time,
        'avg_spent_per_customer': avg_spent_per_customer,
        'top_tier_customers':     top_tier_customers,
    }

    return render(request, 'store/store_customer_report.html', {
        'customers':   customers,
        'kpis':        kpis,
        'filter_type': filter_type,
        'search':      search,
        'start_date':  start_date,
        'end_date':    end_date,
    })


@store_login_required
def store_customer_detail(request, customer_id):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    from django.shortcuts import get_object_or_404
    customer = get_object_or_404(Customer_db, id=customer_id, store=store)

    orders = ServiceOrder_db.objects.filter(
        store=store, customer=customer
    ).select_related('service', 'service__category').order_by('-created_at')

    from django.db.models import Sum, Count
    from decimal import Decimal
    stats = orders.aggregate(
        total_spent  = Sum('total_amount'),
        total_orders = Count('id'),
    )
    total_spent  = stats['total_spent']  or Decimal('0')
    total_orders = stats['total_orders'] or 0
    delivered    = orders.filter(order_status='Delivered').count()
    pending      = orders.filter(order_status='Pending').count()

    return render(request, 'store/store_customer_detail.html', {
        'customer':     customer,
        'orders':       orders,
        'total_spent':  total_spent,
        'total_orders': total_orders,
        'delivered':    delivered,
        'pending':      pending,
    })

# ─────────────────────────────────────────────────────────────────────────────
# PAYMENT VIEWS
# ─────────────────────────────────────────────────────────────────────────────

@store_login_required
def create_razorpay_order(request):
    """POST /store/payment/create-order/  — creates a Razorpay order."""
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        data   = json.loads(request.body)
        amount = int(data.get('amount', 0))   # in paise
        if amount <= 0:
            return JsonResponse({'error': 'Invalid amount'}, status=400)

        rz_order = razorpay_client.order.create({
            'amount':          amount,
            'currency':        'INR',
            'receipt':         data.get('receipt', ''),
            'payment_capture': 1,
        })
        return JsonResponse({
            'id':       rz_order['id'],
            'amount':   rz_order['amount'],
            'currency': rz_order['currency'],
            'key':      settings.RAZORPAY_KEY_ID,
        })
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@store_login_required
def verify_razorpay_payment(request):
    """
    POST /store/payment/verify/
    Called after order is created to link verified payment to it.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        data          = json.loads(request.body)
        rz_order_id   = data.get('razorpay_order_id', '')
        rz_payment_id = data.get('razorpay_payment_id', '')
        rz_signature  = data.get('razorpay_signature', '')

        # Verify signature
        msg       = f"{rz_order_id}|{rz_payment_id}".encode()
        secret    = settings.RAZORPAY_KEY_SECRET.encode()
        generated = hmac.new(secret, msg, hashlib.sha256).hexdigest()
        if generated != rz_signature:
            return JsonResponse({'success': False, 'error': 'Invalid signature'}, status=400)

        store_id     = request.session.get('store_id')
        store        = Store_db.objects.get(id=store_id)
        order_id     = data.get('order_id')
        payment_type = data.get('payment_type', 'full')
        amount_paid  = float(data.get('amount_paid', 0))

        order = ServiceOrder_db.objects.get(order_id=order_id, store=store)
        if payment_type == 'full':
            order.payment_status = 'Paid'
            order.advance_amount = order.total_amount
        else:
            order.payment_status = 'Advance'
            order.advance_amount = amount_paid
        order.save()

        return JsonResponse({'success': True, 'order_id': order.order_id})

    except ServiceOrder_db.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Order not found'}, status=404)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@store_login_required
def record_cash_payment(request):
    """POST /store/payment/cash/  — records a cash payment on an existing order."""
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        data         = json.loads(request.body)
        store_id     = request.session.get('store_id')
        store        = Store_db.objects.get(id=store_id)
        order_id     = data.get('order_id')
        payment_type = data.get('payment_type', 'full')
        advance_amt  = float(data.get('advance_amount', 0))

        order = ServiceOrder_db.objects.get(order_id=order_id, store=store)
        if payment_type == 'full':
            order.payment_status = 'Paid'
            order.advance_amount = order.total_amount
        else:
            order.payment_status = 'Advance'
            order.advance_amount = advance_amt
        order.save()
        return JsonResponse({'success': True, 'order_id': order.order_id})

    except ServiceOrder_db.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Order not found'}, status=404)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# ─────────────────────────────────────────────────────────────────────────────
# UPDATED store_order_form — handles payment fields on POST
# ─────────────────────────────────────────────────────────────────────────────

@store_login_required
def store_order_form(request):
    store_id   = request.session.get('store_id')
    store      = Store_db.objects.get(id=store_id)
    services   = Service_db.objects.filter(status=True).select_related('category')
    categories = Category_db.objects.filter(status='active').order_by('category_name')

    scanner_label = request.GET.get('scanner', '').strip()
    if scanner_label:
        try:
            scanner_obj = Scanner_db.objects.select_related('current_order').get(
                scanner_label=scanner_label
            )
            if scanner_obj.current_order:
                return redirect('store_edit_order',
                                order_id=scanner_obj.current_order.order_id)
        except Scanner_db.DoesNotExist:
            messages.warning(request, f'Scanner "{scanner_label}" not found.')
            scanner_label = ''

    if request.method == 'POST':

        scanner_label_post = request.POST.get('scanner_label', '').strip()

        # ── Customer ─────────────────────────────────────────────────────────
        customer_name = request.POST.get('customer_name', '').strip()
        phone         = request.POST.get('phone', '').strip()
        email         = request.POST.get('email', '').strip() or None
        address       = request.POST.get('address', '').strip() or None

        # ── Product ──────────────────────────────────────────────────────────
        product_type      = request.POST.get('product_type', '').strip()
        product_brand     = request.POST.get('product_brand', '').strip() or None
        product_model     = request.POST.get('product_model', '').strip() or None
        product_color     = request.POST.get('product_color', '').strip() or None
        product_condition = request.POST.get('product_condition', '').strip() or None

        # ── Service ───────────────────────────────────────────────────────────
        service_ids          = request.POST.getlist('service_id')
        special_instructions = request.POST.get('special_instructions', '').strip() or None

        # ── Dates ─────────────────────────────────────────────────────────────
        pickup_date   = request.POST.get('pickup_date') or None
        delivery_date = request.POST.get('delivery_date') or None

        # ── Delivery ──────────────────────────────────────────────────────────
        delivery_type    = request.POST.get('delivery_type', 'store')
        delivery_city    = request.POST.get('delivery_city', '').strip() or None
        delivery_address = request.POST.get('delivery_address', '').strip() or None
        try:
            delivery_charge = round(float(request.POST.get('delivery_charge', '0') or '0'), 2)
        except ValueError:
            delivery_charge = 0.00

        # ── Payment fields ────────────────────────────────────────────────────
        payment_method   = request.POST.get('payment_method', 'pending')   # cash | upi | pending
        payment_type_val = request.POST.get('payment_type', 'pending')     # full | advance | pending
        payment_done     = request.POST.get('payment_done', '0') == '1'
        rz_payment_id    = request.POST.get('razorpay_payment_id', '') or None
        try:
            advance_amount = round(float(request.POST.get('advance_amount', '0') or '0'), 2)
        except ValueError:
            advance_amount = 0.00

        uploaded_files = request.FILES.getlist('product_media')

        # ── Validation ────────────────────────────────────────────────────────
        errors = []
        if not customer_name:
            errors.append('Customer name is required.')
        if not phone or len(phone) != 10 or not phone.isdigit():
            errors.append('A valid 10-digit phone number is required.')
        if email:
            import re
            if not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]+$', email):
                errors.append('Please enter a valid email address.')
        if not product_type:
            errors.append('Product category is required.')
        if not service_ids:
            errors.append('Please select at least one service.')
        if not delivery_city:
            errors.append('City is required.')
        if delivery_type == 'home' and not delivery_address:
            errors.append('Delivery address is required for home delivery.')

        allowed_image_types = ['image/jpeg', 'image/png', 'image/webp']
        allowed_video_types = ['video/mp4', 'video/quicktime', 'video/x-msvideo']
        for f in uploaded_files:
            if f.content_type in allowed_image_types:
                if f.size > 10 * 1024 * 1024:
                    errors.append(f'Image "{f.name}" exceeds 10 MB limit.')
            elif f.content_type in allowed_video_types:
                if f.size > 100 * 1024 * 1024:
                    errors.append(f'Video "{f.name}" exceeds 100 MB limit.')
            else:
                errors.append(f'"{f.name}" is not a supported file type.')

        if errors:
            for err in errors:
                messages.error(request, err)
            return render(request, 'store/store_order_form.html', {
                'services':             services,
                'categories':           categories,
                'form_data':            request.POST,
                'selected_service_ids': service_ids,
                'scanner_label':        scanner_label_post,
                'razorpay_key':         settings.RAZORPAY_KEY_ID,
            })

        selected_services = Service_db.objects.filter(id__in=service_ids)
        if not selected_services.exists():
            messages.error(request, 'Selected services are invalid.')
            return render(request, 'store/store_order_form.html', {
                'services':      services,
                'categories':    categories,
                'form_data':     request.POST,
                'scanner_label': scanner_label_post,
                'razorpay_key':  settings.RAZORPAY_KEY_ID,
            })

        # ── Customer upsert ───────────────────────────────────────────────────
        customer, created = Customer_db.objects.get_or_create(
            store=store, phone=phone,
            defaults={'customer_name': customer_name, 'email': email, 'address': address}
        )
        if not created:
            customer.customer_name = customer_name
            if email:   customer.email   = email
            if address: customer.address = address
            customer.save()

        # ── Totals ────────────────────────────────────────────────────────────
        service_total = sum(float(s.service_price) for s in selected_services)
        total_amount  = service_total   # delivery stored separately; grand_total = total_amount + delivery_charge

        # ── Determine payment_status ──────────────────────────────────────────
        if payment_done:
            if payment_type_val == 'full':
                payment_status = 'Paid'
            else:
                payment_status = 'Advance'
        else:
            payment_status = 'Pending'

        # ── Create Order ──────────────────────────────────────────────────────
        order = ServiceOrder_db.objects.create(
            store                = store,
            customer             = customer,
            product_type         = product_type,
            product_brand        = product_brand,
            product_model        = product_model,
            product_color        = product_color,
            product_condition    = product_condition,
            service              = selected_services.first(),
            special_instructions = special_instructions,
            total_amount         = total_amount,
            advance_amount       = advance_amount if payment_status == 'Advance' else 0,
            pickup_date          = pickup_date,
            delivery_date        = delivery_date,
            delivery_type        = delivery_type,
            delivery_city        = delivery_city,
            delivery_address     = delivery_address,
            delivery_charge      = delivery_charge,
            payment_status       = payment_status,
            order_status         = 'Pending',
            order_type           = 'store',
            scanner_label_used   = scanner_label_post or None,
        )

        for svc in selected_services:
            ServiceOrderItem_db.objects.create(
                order=order, service=svc, price=svc.service_price
            )

        for f in uploaded_files:
            media_type = 'photo' if f.content_type in allowed_image_types else 'video'
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type=media_type)

        # ── Link scanner ───────────────────────────────────────────────────────
        if scanner_label_post:
            try:
                sc = Scanner_db.objects.get(scanner_label=scanner_label_post)
                sc.current_order = order
                sc.status        = 'in_use'
                sc.save()
            except Scanner_db.DoesNotExist:
                pass

        # ── Post-order: verify Razorpay signature if UPI payment ──────────────
        if payment_done and payment_method == 'upi' and rz_payment_id:
            # The signature was stored in sessionStorage client-side.
            # For server-side verification, the client should POST to /store/payment/verify/
            # after redirect. We just mark it recorded here.
            pass

        messages.success(request, f'Order {order.order_id} created successfully!')
        return redirect('store_order_detail', order_id=order.order_id)

    # ── GET ────────────────────────────────────────────────────────────────────
    return render(request, 'store/store_order_form.html', {
        'services':             services,
        'categories':           categories,
        'selected_service_ids': [],
        'scanner_label':        scanner_label,
        'razorpay_key':         settings.RAZORPAY_KEY_ID,
    })













