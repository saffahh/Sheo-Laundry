from functools import wraps
from django.shortcuts import render, redirect, get_object_or_404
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
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q



razorpay_client = razorpay.Client(
    auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
)



# ─────────────────────────────────────────────────────────────────────────────
# RAZORPAY FEE HELPER  — paste this near the top of your views.py,
# alongside the other constants / helpers.
# ─────────────────────────────────────────────────────────────────────────────

RZ_FEE_RATE = Decimal('0.02')   # 2%
RZ_GST_RATE = Decimal('0.18')   # 18% on the fee


def calculate_gateway_fee(base_amount):
    """
    base_amount: services_total + delivery_charge  (Decimal or float)
    Returns (fee, gst_on_fee, grand_total) as Decimal, rounded to 2 d.p.
    """
    from decimal import ROUND_HALF_UP
    amount = Decimal(str(base_amount))
    fee    = (amount * RZ_FEE_RATE).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    gst    = (fee    * RZ_GST_RATE).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    total  = (amount + fee + gst).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return fee, gst, total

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
    from django.utils import timezone
    from datetime import timedelta
    from django.db.models import Sum, Count, Q
    from decimal import Decimal
    import json

    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    today = timezone.now().date()

    # ── TODAY'S Earnings (fixed: filter by today's date) ─────────────────
    total_earnings = ServiceOrder_db.objects.filter(
        store=store, created_at__date=today
    ).aggregate(t=Sum('total_amount'))['t'] or Decimal('0')

    store_sales = ServiceOrder_db.objects.filter(
        store=store, collection_point__isnull=True, created_at__date=today
    ).aggregate(t=Sum('total_amount'))['t'] or Decimal('0')

    cp_sales = ServiceOrder_db.objects.filter(
        store=store, collection_point__isnull=False, created_at__date=today
    ).aggregate(t=Sum('total_amount'))['t'] or Decimal('0')

    # ── Order Counts ─────────────────────────────────────────────────────
    all_orders_qs           = ServiceOrder_db.objects.filter(store=store)
    total_orders_count      = all_orders_qs.count()
    store_orders_count      = all_orders_qs.filter(collection_point__isnull=True).count()
    cp_orders_count         = all_orders_qs.filter(collection_point__isnull=False).count()
    new_orders_count        = all_orders_qs.filter(order_status='Pending').count()
    completed_orders_count  = all_orders_qs.filter(order_status='Delivered').count()
    processing_orders_count = all_orders_qs.filter(order_status='Processing').count()

    store_pct = round((store_orders_count / total_orders_count * 100) if total_orders_count else 0)
    cp_pct    = 100 - store_pct

    # ── Payment Overview ─────────────────────────────────────────────────
    paid_orders_count     = all_orders_qs.filter(payment_status='Paid').count()
    advance_orders_count  = all_orders_qs.filter(payment_status='Advance').count()
    pending_payment_count = all_orders_qs.filter(payment_status='Pending').count()

    paid_revenue    = all_orders_qs.filter(payment_status='Paid').aggregate(
        t=Sum('total_amount'))['t'] or Decimal('0')
    advance_revenue = all_orders_qs.filter(payment_status='Advance').aggregate(
        t=Sum('advance_amount'))['t'] or Decimal('0')
    pending_revenue = all_orders_qs.filter(payment_status='Pending').aggregate(
        t=Sum('total_amount'))['t'] or Decimal('0')

    payment_total = paid_orders_count + advance_orders_count + pending_payment_count
    paid_pct    = round((paid_orders_count    / payment_total * 100) if payment_total else 0)
    advance_pct = round((advance_orders_count / payment_total * 100) if payment_total else 0)
    pending_pct = 100 - paid_pct - advance_pct

    # ── Customers ────────────────────────────────────────────────────────
    total_customers = Customer_db.objects.filter(store=store).count()
    active_pc       = 100

    # ── Collection Points ─────────────────────────────────────────────────
    total_collection_points  = CollectionPoint_db.objects.filter(store=store).count()
    active_collection_points = CollectionPoint_db.objects.filter(store=store, is_active=True).count()

    # ── Sales Chart — last 7 days (weekly) ───────────────────────────────
    chart_data = []
    for i in range(6, -1, -1):
        d     = today - timedelta(days=i)
        total = ServiceOrder_db.objects.filter(
            store=store, created_at__date=d
        ).aggregate(t=Sum('total_amount'))['t'] or 0
        # Show "Today" for today, day name for others
        label = 'Today' if i == 0 else d.strftime('%a %d')
        chart_data.append({'date': label, 'total': float(total)})

    chart_dates_json  = json.dumps([r['date']  for r in chart_data])
    chart_totals_json = json.dumps([r['total'] for r in chart_data])

    # ── Recent Orders ─────────────────────────────────────────────────────
    latest_transactions = ServiceOrder_db.objects.filter(
        store=store
    ).select_related('customer').order_by('-created_at')[:5]

    context = {
        'store':                       store,
        # earnings
        'total_earnings':              total_earnings,
        'store_sales':                 store_sales,
        'cp_sales':                    cp_sales,
        # order counts
        'total_orders_count':          total_orders_count,
        'store_orders_count':          store_orders_count,
        'cp_orders_count':             cp_orders_count,
        'store_pct':                   store_pct,
        'cp_pct':                      cp_pct,
        'new_orders_count':            new_orders_count,
        'completed_orders_count':      completed_orders_count,
        'processing_orders_count':     processing_orders_count,
        # payment overview
        'paid_orders_count':           paid_orders_count,
        'advance_orders_count':        advance_orders_count,
        'pending_payment_count':       pending_payment_count,
        'paid_revenue':                paid_revenue,
        'advance_revenue':             advance_revenue,
        'pending_revenue':             pending_revenue,
        'paid_pct':                    paid_pct,
        'advance_pct':                 advance_pct,
        'pending_pct':                 pending_pct,
        # customers & collection points
        'total_customers':             total_customers,
        'active_pc':                   active_pc,
        'total_collection_points':     total_collection_points,
        'active_collection_points':    active_collection_points,
        # chart
        'chart_dates_json':            chart_dates_json,
        'chart_totals_json':           chart_totals_json,
        # recent orders
        'latest_transactions':         latest_transactions,
    }

    return render(request, 'store/store_home.html', context)

@store_login_required
def store_analytics(request):
    from django.utils import timezone
    from datetime import timedelta
    from django.db.models import Sum, Count, Q
    from decimal import Decimal
    import json

    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    # ── Period filter ─────────────────────────────────────────────────────
    current_period = request.GET.get('period', 'last_week')
    today = timezone.now().date()

    if current_period == 'today':
        start_date = today
        chart_days = 1
    elif current_period == 'last_month':
        start_date = today - timedelta(days=30)
        chart_days = 30
    elif current_period == 'last_3_months':
        start_date = today - timedelta(days=90)
        chart_days = 90
    elif current_period == 'last_6_months':
        start_date = today - timedelta(days=180)
        chart_days = 180
    elif current_period == 'last_year':
        start_date = today - timedelta(days=365)
        chart_days = 365
    else:
        current_period = 'last_week'
        start_date = today - timedelta(days=7)
        chart_days = 7

    orders_qs = ServiceOrder_db.objects.filter(
        store=store,
        created_at__date__gte=start_date,
        created_at__date__lte=today,
    )

    # ── KPI totals ────────────────────────────────────────────────────────
    total_earnings      = orders_qs.aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    total_orders_count  = orders_qs.count()
    store_orders_count  = orders_qs.filter(collection_point__isnull=True).count()
    cp_orders_count     = orders_qs.filter(collection_point__isnull=False).count()

    # ── Order status counts ───────────────────────────────────────────────
    pending_count    = orders_qs.filter(order_status='Pending').count()
    processing_count = orders_qs.filter(order_status='Processing').count()
    shipped_count      = orders_qs.filter(order_status='Shipped').count()
    delivered_count  = orders_qs.filter(order_status='Delivered').count()
    cancelled_count  = orders_qs.filter(order_status='Cancelled').count()

    # ── Payment split ─────────────────────────────────────────────────────
    paid_revenue    = orders_qs.filter(payment_status='Paid').aggregate(
        t=Sum('total_amount'))['t'] or Decimal('0')
    advance_revenue = orders_qs.filter(payment_status='Advance').aggregate(
        t=Sum('advance_amount'))['t'] or Decimal('0')
    pending_revenue = orders_qs.filter(payment_status='Pending').aggregate(
        t=Sum('total_amount'))['t'] or Decimal('0')

    # ── Delivery type ─────────────────────────────────────────────────────
    store_pickup_count  = orders_qs.filter(delivery_type='store').count()
    home_delivery_count = orders_qs.filter(delivery_type='home').count()

    # ── Top customers ─────────────────────────────────────────────────────
    top_customers = (
        orders_qs
        .values('customer__customer_name')
        .annotate(total_spent=Sum('total_amount'))
        .order_by('-total_spent')[:5]
    )

    # ── Top services ─────────────────────────────────────────────────────
    top_services = (
        ServiceOrderItem_db.objects
        .filter(order__store=store, order__created_at__date__gte=start_date)
        .values('service__service_name')
        .annotate(order_count=Count('id'))
        .order_by('-order_count')[:5]
    )

    # ── Chart data ───────────────────────────────────────────────────────
    chart_dates   = []
    chart_totals  = []
    order_data    = []
    customer_data = []

    if chart_days <= 30:
        step = 1
        fmt  = '%d %b'
    elif chart_days <= 90:
        step = 7
        fmt  = '%d %b'
    else:
        step = 30
        fmt  = '%b %Y'

    d = start_date
    while d <= today:
        end_d = min(d + timedelta(days=step - 1), today)
        day_orders = ServiceOrder_db.objects.filter(
            store=store,
            created_at__date__gte=d,
            created_at__date__lte=end_d,
        )
        day_total = day_orders.aggregate(t=Sum('total_amount'))['t'] or 0
        day_count = day_orders.count()
        new_custs = Customer_db.objects.filter(
            store=store,
            created_at__date__gte=d,
            created_at__date__lte=end_d,
        ).count()

        chart_dates.append(d.strftime(fmt))
        chart_totals.append(float(day_total))
        order_data.append(day_count)
        customer_data.append(new_custs)
        d += timedelta(days=step)

    # ── JSON for charts ───────────────────────────────────────────────────
    chart_dates_json       = json.dumps(chart_dates)
    chart_totals_json      = json.dumps(chart_totals)
    order_data_json        = json.dumps(order_data)
    customer_data_json     = json.dumps(customer_data)
    status_labels_json     = json.dumps(['Pending', 'Processing', 'Shipped', 'Delivered', 'Cancelled'])
    status_values_json     = json.dumps([pending_count, processing_count, shipped_count, delivered_count, cancelled_count])
    service_labels_json    = json.dumps([s['service__service_name'].capitalize() for s in top_services])
    service_values_json    = json.dumps([s['order_count'] for s in top_services])
    top_customer_labels_json = json.dumps([c['customer__customer_name'] for c in top_customers])
    top_customer_values_json = json.dumps([float(c['total_spent']) for c in top_customers])

    context = {
        'store':                     store,
        'current_period':            current_period,
        # KPIs
        'total_earnings':            total_earnings,
        'total_orders_count':        total_orders_count,
        'store_orders_count':        store_orders_count,
        'cp_orders_count':           cp_orders_count,
        # Order status
        'pending_count':             pending_count,
        'processing_count':          processing_count,
        'shipped_count':             shipped_count,
        'delivered_count':           delivered_count,
        'cancelled_count':           cancelled_count,
        # Payment
        'paid_revenue':              paid_revenue,
        'advance_revenue':           advance_revenue,
        'pending_revenue':           pending_revenue,
        # Delivery
        'store_pickup_count':        store_pickup_count,
        'home_delivery_count':       home_delivery_count,
        # Top lists
        'top_customers':             top_customers,
        'top_services':              top_services,
        # Chart JSON
        'chart_dates_json':          chart_dates_json,
        'chart_totals_json':         chart_totals_json,
        'order_data_json':           order_data_json,
        'customer_data_json':        customer_data_json,
        'status_labels_json':        status_labels_json,
        'status_values_json':        status_values_json,
        'service_labels_json':       service_labels_json,
        'service_values_json':       service_values_json,
        'top_customer_labels_json':  top_customer_labels_json,
        'top_customer_values_json':  top_customer_values_json,
    }

    return render(request, 'store/store_analytics.html', context)


@store_login_required
def customer_lookup(request):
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
# SCAN
# ─────────────────────────────────────────────
@store_login_required
def store_scan(request):
    return render(request, 'store/store_scan.html')


@store_login_required
def store_scan_lookup(request):
    from urllib.parse import urlparse, parse_qs

    raw = request.GET.get('barcode', '').strip()

    if not raw:
        return JsonResponse({'status': 'not_found'})

    if raw.startswith('http://') or raw.startswith('https://'):
        try:
            parsed  = urlparse(raw)
            params  = parse_qs(parsed.query)
            barcode = params.get('barcode', [None])[0]
            if not barcode:
                return JsonResponse({'status': 'not_found'})
        except Exception:
            return JsonResponse({'status': 'not_found'})
    else:
        barcode = raw

    barcode = barcode.strip()

    try:
        scanner = Scanner_db.objects.select_related('current_order').get(
            scanner_label=barcode
        )
    except Scanner_db.DoesNotExist:
        return JsonResponse({'status': 'not_found'})

    if scanner.current_order:
        order = scanner.current_order
        return JsonResponse({
            'status':       'found',
            'order_id':     order.order_id,
            'redirect_url': f'/store/orders/{order.order_id}/edit/',
        })

    return JsonResponse({
        'status':       'no_order',
        'redirect_url': f'/store/order/new/?scanner={barcode}',
    })


# ─────────────────────────────────────────────
# ALL ORDERS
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

    orders = (
        ServiceOrder_db.objects
        .filter(store=store)
        .select_related('customer', 'service', 'collection_point')
        .prefetch_related('items__service')
        .order_by('-created_at')
    )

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
    page_obj    = paginator.get_page(page_number)

    for order in page_obj:
        if order.items.exists():
            order.services_str = ', '.join(
                item.service.get_service_name_display()
                for item in order.items.all()
                if item.service
            )
        elif order.service:
            order.services_str = order.service.get_service_name_display()
        else:
            order.services_str = '—'

        order.pay_label = order.payment_status

        grand_total = order.total_amount
        if order.payment_status == 'Paid':
            order.paid_display = grand_total
        elif order.payment_status == 'Advance':
            order.paid_display = order.advance_amount
        else:
            order.paid_display = 0

        order.balance_display = max(grand_total - order.paid_display, 0)

    return render(request, 'store/store_all_orders.html', {
        'orders':          page_obj,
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


# ─────────────────────────────────────────────
# ORDER DETAIL  ← updated with transactions
# ─────────────────────────────────────────────
# Replace your existing store_order_detail view in store_views.py

@store_login_required
def store_order_detail(request, order_id):
    store_id = request.session.get("store_id")
    store    = Store_db.objects.get(id=store_id)

    order = ServiceOrder_db.objects.select_related(
        "customer",
        "service",
        "service__category",
    ).prefetch_related(
        "items__service",
        "items__service__category",
        "media",
        "transactions",
        "sc_status_updates",
        "status_logs",
    ).get(order_id=order_id, store=store)

    # Handle Cancel Order POST
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action == "cancel_order":
            if order.order_status not in ("Delivered", "Cancelled", "Processing", "Shipped"):
                order.order_status = "Cancelled"
                order.save()
                OrderStatusLog_db.objects.create(
                    order          = order,
                    order_status   = "Cancelled",
                    payment_status = order.payment_status,
                    note           = "Cancelled by store.",
                    updated_by     = request.session.get("store_name", "Store"),
                )
                messages.success(request, f"Order {order.order_id} has been cancelled.")
            else:
                messages.error(request, f"Order cannot be cancelled — current status: {order.order_status}.")
        return redirect("store_order_detail", order_id=order_id)

    # ── Merge and sort all timeline events by created_at ─────────────────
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

    # Sort newest first
    timeline_events.sort(key=lambda x: x['created_at'], reverse=True)

    total_paid_txn = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    last_txn       = order.transactions.order_by('transaction_no').last()

    # Store can only edit/cancel if status is Pending
    store_can_edit = order.order_status == 'Pending'

    return render(request, "store/store_order_detail.html", {
        "order":            order,
        "total_paid_txn":   total_paid_txn,
        "last_txn":         last_txn,
        "timeline_events":  timeline_events,
        "store_can_edit":   store_can_edit,
    })

@store_login_required
def store_update_order_status(request, order_id):
    if request.method == "POST":
        store_id = request.session.get("store_id")
        store    = Store_db.objects.get(id=store_id)
        order    = ServiceOrder_db.objects.get(order_id=order_id, store=store)
        new_status = request.POST.get("status")
        valid = ["Pending", "Processing", "Shipped", "Delivered", "Cancelled"]
        if new_status in valid:
            order.order_status = new_status
            order.save()
            messages.success(request, f"Order {order.order_id} marked as {new_status}.")
        else:
            messages.error(request, "Invalid status.")
    return redirect("store_order_detail", order_id=order_id)




# ─────────────────────────────────────────────
# CUSTOMER LIST
# ─────────────────────────────────────────────
@store_login_required
def store_customers(request):
    store_id   = request.session.get('store_id')
    store      = Store_db.objects.get(id=store_id)
    active_tab = request.GET.get('tab', 'all')
    query      = request.GET.get('q', '').strip()

    customers = Customer_db.objects.filter(store=store).annotate(
        actual_total_spent=Sum('orders__total_amount'),
        order_count=Count('orders'),
        last_seen=Max('orders__created_at'),
    ).order_by('-last_seen')

    thirty_days_ago = timezone.now() - timedelta(days=30)
    if active_tab == 'new':
        customers = customers.filter(created_at__gte=thirty_days_ago)
    elif active_tab == 'returning':
        customers = customers.filter(order_count__gt=1)

    if query:
        customers = customers.filter(
            Q(customer_name__icontains=query) |
            Q(email__icontains=query) |
            Q(phone__icontains=query) |
            Q(address__icontains=query)
        )

    total_customers = Customer_db.objects.filter(store=store).count()
    new_this_month  = Customer_db.objects.filter(store=store, created_at__gte=thirty_days_ago).count()
    returning_count = Customer_db.objects.filter(store=store).annotate(
        oc=Count('orders')
    ).filter(oc__gt=1).count()
    total_revenue   = ServiceOrder_db.objects.filter(store=store).aggregate(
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
# ─────────────────────────────────────────────────────────────────────────────
# 4. store_customer_detail — no changes needed, pincode is on customer object
# ─────────────────────────────────────────────────────────────────────────────
@store_login_required
def store_customer_detail(request, customer_id):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)
    customer = get_object_or_404(Customer_db, id=customer_id, store=store)

    orders = ServiceOrder_db.objects.filter(
        store=store, customer=customer
    ).select_related('service', 'service__category').order_by('-created_at')

    stats = orders.aggregate(
        total_spent  = Sum('total_amount'),
        total_orders = Count('id'),
    )
    total_spent    = stats['total_spent']  or Decimal('0')
    total_orders   = stats['total_orders'] or 0
    delivered      = orders.filter(order_status='Delivered').count()
    pending_orders = orders.filter(order_status='Pending').count()

    return render(request, 'store/store_customer_detail.html', {
        'customer':       customer,
        'orders':         orders,
        'total_spent':    total_spent,
        'total_orders':   total_orders,
        'completed':      delivered,      # ← was incorrectly 'completed' variable
        'pending_orders': pending_orders,
    })


# ─────────────────────────────────────────────
# ORDER REPORT
# ─────────────────────────────────────────────
@store_login_required
def store_order_report(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    date_range     = request.GET.get('date_range', 'all')
    payment_status = request.GET.get('payment_status', '')
    order_status   = request.GET.get('order_status', '')
    start_date     = request.GET.get('start_date', '')
    end_date       = request.GET.get('end_date', '')
    search         = request.GET.get('search', '').strip()

    orders_qs = ServiceOrder_db.objects.filter(store=store).select_related(
        'customer', 'service'
    ).prefetch_related('items__service').order_by('-created_at')

    today = timezone.now().date()

    if start_date or end_date:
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

    if order_status:
        orders_qs = orders_qs.filter(order_status=order_status)
    if payment_status:
        orders_qs = orders_qs.filter(payment_status=payment_status)

    if search:
        orders_qs = orders_qs.filter(
            Q(order_id__icontains=search) |
            Q(customer__customer_name__icontains=search) |
            Q(customer__phone__icontains=search) |
            Q(product_type__icontains=search)
        )

    order_rows = []
    for order in orders_qs:
        total = float(order.total_amount or 0)

        if order.payment_status == 'Paid':
            amount_paid = total
            pay_label   = 'Paid'
        elif order.payment_status == 'Advance':
            amount_paid = float(order.advance_amount or 0)
            pay_label   = 'Advance'
        else:
            amount_paid = 0.0
            pay_label   = 'Pending'

        balance_due = round(total - amount_paid, 2)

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
            'order_id':      order.order_id,
            'customer':      order.customer,
            'product_type':  order.product_type,
            'services_str':  services_str,
            'order_status':  order.order_status,
            'pay_label':     pay_label,
            'total':         total,
            'amount_paid':   amount_paid,
            'balance_due':   balance_due,
            'date':          order.created_at,
            'delivery_type': order.delivery_type,
        })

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
    from django.db.models import Q, Sum, Count, Max, DecimalField, Case, When, F
    from django.db.models.functions import Coalesce

    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    filter_type = request.GET.get('filter_type', 'top_spenders')
    search      = request.GET.get('search', '').strip()
    start_date  = request.GET.get('start_date', '')
    end_date    = request.GET.get('end_date', '')

    date_filter   = Q()
    recent_filter = Q()

    if start_date:
        date_filter   &= Q(orders__created_at__date__gte=start_date)
        recent_filter &= Q(orders__created_at__date__gte=start_date)
    if end_date:
        date_filter   &= Q(orders__created_at__date__lte=end_date)
        recent_filter &= Q(orders__created_at__date__lte=end_date)

    from django.db.models import DecimalField as DF
    paid_amount_expr = Sum(
        Case(
            When(Q(orders__payment_status='Paid') & date_filter,
                 then=F('orders__total_amount')),
            When(Q(orders__payment_status='Advance') & date_filter,
                 then=F('orders__advance_amount')),
            default=0,
            output_field=DF()
        )
    )

    customers = Customer_db.objects.filter(store=store).annotate(
        total_spent = Coalesce(paid_amount_expr, Decimal('0'), output_field=DF()),
        order_count = Count('orders', filter=date_filter, distinct=True),
        last_seen   = Max('orders__created_at', filter=recent_filter),
    )

    if search:
        customers = customers.filter(
            Q(customer_name__icontains=search) |
            Q(phone__icontains=search)         |
            Q(email__icontains=search)         |
            Q(address__icontains=search)
        )

    if filter_type == 'most_ordered':
        customers = customers.order_by('-order_count', '-total_spent')
    elif filter_type == 'newest':
        customers = customers.order_by('-created_at')
    else:
        customers = customers.order_by('-total_spent', '-order_count')

    kpi_paid_expr = Sum(
        Case(
            When(orders__payment_status='Paid',    then=F('orders__total_amount')),
            When(orders__payment_status='Advance', then=F('orders__advance_amount')),
            default=0,
            output_field=DF()
        )
    )

    all_customers = Customer_db.objects.filter(store=store).annotate(
        total_spent = Coalesce(kpi_paid_expr, Decimal('0'), output_field=DF()),
        order_count = Count('orders', distinct=True),
    )

    total_customers        = all_customers.count()
    total_revenue_all_time = all_customers.aggregate(t=Sum('total_spent'))['t'] or Decimal('0')
    avg_spent_per_customer = (total_revenue_all_time / total_customers) if total_customers else Decimal('0')
    top_tier_customers     = all_customers.filter(total_spent__gt=avg_spent_per_customer).count()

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


# ─────────────────────────────────────────────────────────────────────────────
# PAYMENT VIEWS  ← updated with transaction logging
# ─────────────────────────────────────────────────────────────────────────────

@store_login_required
def create_razorpay_order(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST required'}, status=405)
    try:
        data   = json.loads(request.body)
        amount = int(data.get('amount', 0))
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

        # Calculate how much has already been paid via previous transactions
        already_paid_sum = PaymentTransaction_db.objects.filter(
            order=order
        ).aggregate(t=Sum('amount'))['t'] or Decimal('0')
        balance_due = max(Decimal(str(order.total_amount)) - already_paid_sum, Decimal('0'))

        if payment_type == 'full':
            order.payment_status = 'Paid'
            order.advance_amount = order.total_amount
            # Log only the remaining balance (not the full total again)
            txn_amount = float(balance_due) if balance_due > 0 else float(order.total_amount)
        else:
            order.payment_status = 'Advance'
            order.advance_amount = amount_paid
            txn_amount = amount_paid

        order.save()

        # ── Log transaction — skip if this payment_id already recorded ────
        already_logged = PaymentTransaction_db.objects.filter(
            order=order, razorpay_payment_id=rz_payment_id
        ).exists()
        if not already_logged:
            txn_count = PaymentTransaction_db.objects.filter(order=order).count()
            PaymentTransaction_db.objects.create(
                order               = order,
                transaction_no      = txn_count + 1,
                payment_type        = payment_type,
                payment_method      = 'upi',
                amount              = Decimal(str(txn_amount)),
                razorpay_payment_id = rz_payment_id,
                razorpay_order_id   = rz_order_id,
                paid_by             = store.store_name,
            )

        return JsonResponse({'success': True, 'order_id': order.order_id})

    except ServiceOrder_db.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Order not found'}, status=404)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@store_login_required
def record_cash_payment(request):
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

        # Calculate how much has already been paid via previous transactions
        already_paid_sum = PaymentTransaction_db.objects.filter(
            order=order
        ).aggregate(t=Sum('amount'))['t'] or Decimal('0')
        balance_due = max(Decimal(str(order.total_amount)) - already_paid_sum, Decimal('0'))

        if payment_type == 'full':
            order.payment_status = 'Paid'
            order.advance_amount = order.total_amount
            # Log only the remaining balance (not the full total again)
            txn_amount = float(balance_due) if balance_due > 0 else float(order.total_amount)
        else:
            order.payment_status = 'Advance'
            order.advance_amount = advance_amt
            txn_amount = advance_amt

        order.save()

        # ── Log transaction — skip duplicates ────────────────────────────
        # Block duplicate full payments
        already_full = payment_type == 'full' and PaymentTransaction_db.objects.filter(
            order=order, payment_type='full'
        ).exists()

        # Block duplicate advance — if an advance of the same amount was logged
        # in the last 60 seconds (catches UPI + cash double-fire)
        from django.utils import timezone as tz
        from datetime import timedelta
        already_advance = payment_type == 'advance' and PaymentTransaction_db.objects.filter(
            order=order,
            payment_type='advance',
            amount=Decimal(str(txn_amount)),
            created_at__gte=tz.now() - timedelta(seconds=60)
        ).exists()

        if not already_full and not already_advance:
            txn_count = PaymentTransaction_db.objects.filter(order=order).count()
            PaymentTransaction_db.objects.create(
                order          = order,
                transaction_no = txn_count + 1,
                payment_type   = payment_type,
                payment_method = 'cash',
                amount         = Decimal(str(txn_amount)),
                paid_by        = store.store_name,
            )

        return JsonResponse({'success': True, 'order_id': order.order_id})

    except ServiceOrder_db.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Order not found'}, status=404)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)




# ─────────────────────────────────────────────────────────────────────────────
# ORDER FORM (Create)  — replace your existing store_order_form view entirely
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
 
        customer_name = request.POST.get('customer_name', '').strip()
        phone         = request.POST.get('phone', '').strip()
        email         = request.POST.get('email', '').strip() or None
        address       = request.POST.get('address', '').strip() or None
 
        product_type      = request.POST.get('product_type', '').strip()
        product_brand     = request.POST.get('product_brand', '').strip() or None
        product_model     = request.POST.get('product_model', '').strip() or None
        product_color     = request.POST.get('product_color', '').strip() or None
        product_condition = request.POST.get('product_condition', '').strip() or None
 
        service_ids          = request.POST.getlist('service_id')
        special_instructions = request.POST.get('special_instructions', '').strip() or None
 
        pickup_date   = request.POST.get('pickup_date') or None
        delivery_date = request.POST.get('delivery_date') or None
 
        delivery_type    = request.POST.get('delivery_type', 'store')
        delivery_city    = request.POST.get('delivery_city', '').strip() or None
        delivery_pincode = request.POST.get('delivery_pincode', '').strip() or None
        delivery_address = request.POST.get('delivery_address', '').strip() or None
        try:
            delivery_charge = Decimal(str(round(float(request.POST.get('delivery_charge', '0') or '0'), 2)))
        except ValueError:
            delivery_charge = Decimal('0.00')
 
        payment_method   = request.POST.get('payment_method', 'pending')
        payment_type_val = request.POST.get('payment_type', 'pending')
        payment_done     = request.POST.get('payment_done', '0') == '1'
        rz_payment_id    = request.POST.get('razorpay_payment_id', '') or None
        rz_order_id_post = request.POST.get('razorpay_order_id', '') or None
        try:
            advance_amount = Decimal(str(round(float(request.POST.get('advance_amount', '0') or '0'), 2)))
        except ValueError:
            advance_amount = Decimal('0.00')
 
        # ── Gateway fee flag from frontend ────────────────────────────────
        # '1' only when the user selected UPI/Razorpay as payment method.
        # We honour this flag AND double-check against the payment_method field.
        apply_fee = (
            request.POST.get('apply_gateway_fee', '0') == '1'
            or payment_method == 'upi'
        )
 
        uploaded_files = request.FILES.getlist('product_media')
 
        # ── Validation ────────────────────────────────────────────────────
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
        if delivery_pincode and (not delivery_pincode.isdigit() or len(delivery_pincode) != 6):
            errors.append('Pincode must be exactly 6 digits.')
        if delivery_type == 'home' and not delivery_address:
            errors.append('Delivery address is required for home delivery.')
 
        allowed_image_types = ['image/jpeg', 'image/png', 'image/webp']
        allowed_video_types = ['video/mp4', 'video/quicktime', 'video/x-msvideo']
        for f in uploaded_files:
            if f.content_type in allowed_image_types:
                if f.size > 10 * 1024 * 1024:
                    errors.append(f'Image "{f.name}" exceeds 10 MB limit.')
            elif f.content_type in allowed_video_types:
                if f.size > 25 * 1024 * 1024:
                    errors.append(f'Video "{f.name}" exceeds the 25 MB limit.')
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
 
        # ── Customer ──────────────────────────────────────────────────────
        customer, created = Customer_db.objects.get_or_create(
            store=store, phone=phone,
            defaults={'customer_name': customer_name, 'email': email, 'address': address}
        )
        if not created:
            customer.customer_name = customer_name
            if email:   customer.email   = email
            if address: customer.address = address
            customer.save()
 
        # ── Calculate total — fee only for UPI ────────────────────────────
        service_total = sum(Decimal(str(s.service_price)) for s in selected_services)
        base_total    = service_total + delivery_charge
 
        if apply_fee:
            gw_fee, gw_gst, total_amount = calculate_gateway_fee(base_total)
            fee_note = (
                f'Services: ₹{service_total} | Delivery: ₹{delivery_charge} | '
                f'Gateway Fee (2%): ₹{gw_fee} | GST on Fee (18%): ₹{gw_gst} | '
                f'Payment: UPI/Razorpay'
            )
        else:
            # Cash — no gateway fee
            gw_fee, gw_gst = Decimal('0.00'), Decimal('0.00')
            total_amount   = base_total
            fee_note       = (
                f'Services: ₹{service_total} | Delivery: ₹{delivery_charge} | '
                f'Payment: Cash (no gateway fee)'
            )
 
        # ── Payment status ────────────────────────────────────────────────
        if payment_done:
            payment_status = 'Paid' if payment_type_val == 'full' else 'Advance'
        else:
            payment_status = 'Pending'
 
        # ── Create Order ──────────────────────────────────────────────────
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
            total_amount         = total_amount,   # fee-inclusive for UPI, clean for cash
            advance_amount       = advance_amount if payment_status == 'Advance' else Decimal('0'),
            notes                = fee_note,       # audit trail
            pickup_date          = pickup_date,
            delivery_date        = delivery_date,
            delivery_type        = delivery_type,
            delivery_city        = delivery_city,
            delivery_pincode     = delivery_pincode,
            delivery_address     = delivery_address,
            delivery_charge      = delivery_charge,
            gateway_fee          = gw_fee,       # already calculated above
            gateway_gst          = gw_gst,
            payment_status       = payment_status,
            order_status         = 'Pending',
            order_type           = 'store',
            scanner_label_used   = scanner_label_post or None,
        )
 
        # ── Order items ───────────────────────────────────────────────────
        for svc in selected_services:
            ServiceOrderItem_db.objects.create(
                order=order, service=svc, price=svc.service_price
            )
 
        # ── Media uploads ─────────────────────────────────────────────────
        for f in uploaded_files:
            media_type = 'photo' if f.content_type in allowed_image_types else 'video'
            ServiceOrderMedia_db.objects.create(order=order, file=f, media_type=media_type)
 
        # ── Link scanner ──────────────────────────────────────────────────
        if scanner_label_post:
            try:
                sc = Scanner_db.objects.get(scanner_label=scanner_label_post)
                sc.current_order = order
                sc.status        = 'in_use'
                sc.save()
                order.scanner           = sc
                order.scanner_code_used = sc.scanner_code
                order.save(update_fields=['scanner', 'scanner_code_used'])
            except Scanner_db.DoesNotExist:
                pass
 
        # ── Log initial payment transaction ───────────────────────────────
        if payment_done and payment_status != 'Pending':
            txn_amount = total_amount if payment_type_val == 'full' else advance_amount
            PaymentTransaction_db.objects.create(
                order               = order,
                transaction_no      = 1,
                payment_type        = payment_type_val,
                payment_method      = payment_method if payment_method != 'pending' else 'cash',
                amount              = txn_amount,
                razorpay_payment_id = rz_payment_id,
                razorpay_order_id   = rz_order_id_post,
                paid_by             = store.store_name,
            )
 
        messages.success(request, f'Order {order.order_id} created successfully!')
        return redirect('store_order_detail', order_id=order.order_id)
 
    return render(request, 'store/store_order_form.html', {
        'services':             services,
        'categories':           categories,
        'selected_service_ids': [],
        'scanner_label':        scanner_label,
        'razorpay_key':         settings.RAZORPAY_KEY_ID,
    })
 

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

    current_service_ids = list(order.items.values_list('service_id', flat=True))
    if not current_service_ids and order.service_id:
        current_service_ids = [order.service_id]

    if request.method == 'POST':

        customer_name = request.POST.get('customer_name', '').strip()
        phone         = request.POST.get('phone', '').strip()
        email         = request.POST.get('email', '').strip() or None
        address       = request.POST.get('address', '').strip() or None

        product_type      = request.POST.get('product_type', '').strip()
        product_brand     = request.POST.get('product_brand', '').strip() or None
        product_model     = request.POST.get('product_model', '').strip() or None
        product_color     = request.POST.get('product_color', '').strip() or None
        product_condition = request.POST.get('product_condition', '').strip() or None

        service_ids          = request.POST.getlist('service_id')
        special_instructions = request.POST.get('special_instructions', '').strip() or None

        pickup_date   = request.POST.get('pickup_date') or None
        delivery_date = request.POST.get('delivery_date') or None

        delivery_type    = request.POST.get('delivery_type', 'store')
        delivery_city    = request.POST.get('delivery_city', '').strip() or None
        delivery_pincode = request.POST.get('delivery_pincode', '').strip() or None
        delivery_address = request.POST.get('delivery_address', '').strip() or None

        try:
            delivery_charge = round(float(request.POST.get('delivery_charge', '0') or '0'), 2)
        except ValueError:
            delivery_charge = 0.00

        payment_action = request.POST.get('payment_action', '')
        try:
            new_advance_amount = round(float(request.POST.get('new_advance_amount', '0') or '0'), 2)
        except ValueError:
            new_advance_amount = 0.0

        uploaded_files   = request.FILES.getlist('product_media')
        delete_media_ids = request.POST.getlist('delete_media')

        # ── Validation ────────────────────────────────────────────────────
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
        if delivery_pincode and (not delivery_pincode.isdigit() or len(delivery_pincode) != 6):
            errors.append('Pincode must be exactly 6 digits.')
        if delivery_type == 'home' and not delivery_address:
            errors.append('Delivery address is required for home delivery.')

        allowed_image_types = ['image/jpeg', 'image/png', 'image/webp']
        allowed_video_types = ['video/mp4', 'video/quicktime', 'video/x-msvideo']

        for f in uploaded_files:
            if f.content_type in allowed_image_types:
                if f.size > 10 * 1024 * 1024:
                    errors.append(f'Image "{f.name}" exceeds the 10 MB limit.')
            elif f.content_type in allowed_video_types:
                if f.size > 25 * 1024 * 1024:
                    errors.append(f'Video "{f.name}" exceeds the 25 MB limit.')
            else:
                errors.append(f'"{f.name}" is not a supported file type.')

        if errors:
            for err in errors:
                messages.error(request, err)
            return render(request, 'store/store_edit_order.html', {
                'order':                order,
                'services':             services,
                'categories':           categories,
                'selected_service_ids': [int(i) for i in service_ids],
                'razorpay_key':         settings.RAZORPAY_KEY_ID,
            })

        selected_services = Service_db.objects.filter(id__in=service_ids)
        if not selected_services.exists():
            messages.error(request, 'Selected services are invalid.')
            return render(request, 'store/store_edit_order.html', {
                'order':                order,
                'services':             services,
                'categories':           categories,
                'selected_service_ids': current_service_ids,
                'razorpay_key':         settings.RAZORPAY_KEY_ID,
            })

        # ── Customer ──────────────────────────────────────────────────────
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
        if email:   customer.email   = email
        if address: customer.address = address
        customer.save()

        # ── Recalculate total ─────────────────────────────────────────────
        service_total = sum(Decimal(str(s.service_price)) for s in selected_services)
        total_amount  = service_total + Decimal(str(delivery_charge))

        # ── Save order fields ─────────────────────────────────────────────
        order.customer             = customer
        order.product_type         = product_type
        order.product_brand        = product_brand
        order.product_model        = product_model
        order.product_color        = product_color
        order.product_condition    = product_condition
        order.service              = selected_services.first()
        order.special_instructions = special_instructions
        order.total_amount         = total_amount
        order.pickup_date          = pickup_date
        order.delivery_date        = delivery_date
        order.delivery_type        = delivery_type
        order.delivery_city        = delivery_city
        order.delivery_pincode     = delivery_pincode
        order.delivery_address     = delivery_address
        order.delivery_charge      = Decimal(str(delivery_charge))
        order.save()

        # ── Reconcile payment status against actual transactions ──────────
        already_paid_sum = PaymentTransaction_db.objects.filter(
            order=order
        ).aggregate(t=Sum('amount'))['t'] or Decimal('0')

        if order.payment_status == 'Paid' and already_paid_sum < total_amount:
            order.payment_status = 'Advance'
            order.advance_amount = already_paid_sum
            order.save(update_fields=['payment_status', 'advance_amount'])
            messages.warning(
                request,
                f'Order total increased to ₹{total_amount:.2f}. '
                f'₹{already_paid_sum:.2f} already collected — status changed to Advance. '
                f'Balance due: ₹{(total_amount - already_paid_sum):.2f}.'
            )

        # ── Payment action (new payment recorded from the edit form) ──────
        rz_payment_id_post = request.POST.get('razorpay_payment_id', '').strip()
        upi_already_logged = bool(rz_payment_id_post)

        if payment_action == 'full':
            already_full = PaymentTransaction_db.objects.filter(
                order=order, payment_type='full'
            ).exists()
            if not already_full:
                already_paid_sum = PaymentTransaction_db.objects.filter(
                    order=order
                ).aggregate(t=Sum('amount'))['t'] or Decimal('0')
                balance_due = max(total_amount - already_paid_sum, Decimal('0'))
                txn_amount  = balance_due if balance_due > 0 else total_amount

                order.payment_status = 'Paid'
                order.advance_amount = total_amount
                order.save(update_fields=['payment_status', 'advance_amount'])

                if not upi_already_logged:
                    txn_count = PaymentTransaction_db.objects.filter(order=order).count()
                    PaymentTransaction_db.objects.create(
                        order          = order,
                        transaction_no = txn_count + 1,
                        payment_type   = 'full',
                        payment_method = 'cash',
                        amount         = txn_amount,
                        paid_by        = store.store_name,
                    )
                messages.success(request, f'Payment recorded — order {order.order_id} is now fully paid.')
            else:
                messages.info(request, f'Order {order.order_id} is already fully paid — no duplicate transaction logged.')

        elif payment_action == 'advance' and new_advance_amount > 0:
            order.advance_amount = Decimal(str(new_advance_amount))
            order.payment_status = 'Advance'
            order.save(update_fields=['payment_status', 'advance_amount'])

            if not upi_already_logged:
                txn_count = PaymentTransaction_db.objects.filter(order=order).count()
                PaymentTransaction_db.objects.create(
                    order          = order,
                    transaction_no = txn_count + 1,
                    payment_type   = 'advance',
                    payment_method = 'cash',
                    amount         = Decimal(str(new_advance_amount)),
                    paid_by        = store.store_name,
                )
            messages.success(request, f'Advance of ₹{new_advance_amount} recorded for order {order.order_id}.')

        # ── Rebuild order items ───────────────────────────────────────────
        order.items.all().delete()
        for svc in selected_services:
            ServiceOrderItem_db.objects.create(
                order=order, service=svc, price=svc.service_price,
            )

        # ── Delete marked media ───────────────────────────────────────────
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

        # ── Upload new media ──────────────────────────────────────────────
        for f in uploaded_files:
            media_type = 'photo' if f.content_type in allowed_image_types else 'video'
            ServiceOrderMedia_db.objects.create(
                order=order, file=f, media_type=media_type,
            )

        # ── Build descriptive timeline note ───────────────────────────────
        change_parts = []

        service_names = ', '.join(
            svc.get_service_name_display() for svc in selected_services
        )
        change_parts.append(f'Services: {service_names}')

        if delete_media_ids or uploaded_files:
            media_parts = []
            if delete_media_ids:
                media_parts.append(f'{len(delete_media_ids)} file(s) removed')
            if uploaded_files:
                media_parts.append(f'{len(uploaded_files)} file(s) added')
            change_parts.append('Media: ' + ', '.join(media_parts))

        if payment_action == 'full':
            change_parts.append(f'Payment: fully paid (₹{total_amount:.2f})')
        elif payment_action == 'advance' and new_advance_amount > 0:
            change_parts.append(f'Payment: advance recorded (₹{new_advance_amount:.2f})')

        edit_note = ' | '.join(change_parts)

        # ── Log edit in order timeline ────────────────────────────────────
        OrderStatusLog_db.objects.create(
            order          = order,
            order_status   = order.order_status,
            payment_status = order.payment_status,
            note           = edit_note,
            updated_by     = request.session.get('store_name', 'Store'),
        )

        messages.success(request, f'Order {order.order_id} updated successfully.')
        return redirect('store_order_detail', order_id=order.order_id)

    return render(request, 'store/store_edit_order.html', {
        'order':                order,
        'services':             services,
        'categories':           categories,
        'selected_service_ids': current_service_ids,
        'razorpay_key':         settings.RAZORPAY_KEY_ID,
    })
@store_login_required
def store_profile(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    if request.method == 'POST':
        form_type = request.POST.get('form_type')

        # ── Store Info Update ─────────────────────────────────────────────
        if form_type == 'store_update':
            store_name = request.POST.get('store_name', '').strip()
            location   = request.POST.get('location', '').strip()
            address    = request.POST.get('address', '').strip()
            pincode    = request.POST.get('pincode', '').strip() or None

            if not store_name or not location:
                messages.error(request, 'Store name and location are required.')
            else:
                store.store_name = store_name
                store.location   = location
                store.address    = address or None
                store.pincode    = pincode
                store.save()
                request.session['store_name'] = store.store_name
                messages.success(request, 'Store information updated successfully.')

        # ── Owner Settings Update ─────────────────────────────────────────
        elif form_type == 'operator_update':
            operator_name = request.POST.get('operator_name', '').strip()
            phone         = request.POST.get('phone', '').strip()
            email         = request.POST.get('email', '').strip()

            if not operator_name or not phone or not email:
                messages.error(request, 'All owner fields are required.')
            elif len(phone) != 10 or not phone.isdigit():
                messages.error(request, 'Enter a valid 10-digit phone number.')
            else:
                if Store_db.objects.filter(owner_email=email).exclude(id=store.id).exists():
                    messages.error(request, 'This email is already in use by another store.')
                else:
                    store.owner_full_name = operator_name
                    store.owner_phone     = phone
                    store.owner_email     = email
                    store.save()
                    request.session['owner_name'] = store.owner_full_name
                    messages.success(request, 'Owner profile updated successfully.')

        # ── Password Update ───────────────────────────────────────────────
        elif form_type == 'password_update':
            current_password = request.POST.get('current_password', '')
            new_password     = request.POST.get('new_password', '')
            confirm_password = request.POST.get('confirm_password', '')

            if store.password != current_password:
                messages.error(request, 'Current password is incorrect.')
            elif len(new_password) < 6:
                messages.error(request, 'New password must be at least 6 characters.')
            elif new_password != confirm_password:
                messages.error(request, 'New passwords do not match.')
            else:
                store.password = new_password
                store.save()
                messages.success(request, 'Password changed successfully.')

        return redirect('store_profile')

    return render(request, 'store/store_profile.html', {'store': store})


@store_login_required
def reset_scanner(request, order_id):
    if request.method != 'POST':
        return redirect('store_order_detail', order_id=order_id)
    
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)
    order    = ServiceOrder_db.objects.get(order_id=order_id, store=store)

    if order.scanner:
        order.scanner.reset()       # sets current_order=None, status='available'
        order.scanner = None        # unlink from order
        order.save()
        messages.success(request, f'Scanner tag released and available for reuse.')
    else:
        messages.warning(request, 'No active scanner tag linked to this order.')

    return redirect('store_order_detail', order_id=order_id)

@store_login_required
def store_cp_orders(request):
    from django.db.models import Q, Sum
    from django.core.paginator import Paginator

    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    active_status = request.GET.get('status', 'all')
    query         = request.GET.get('q', '').strip()
    from_date     = request.GET.get('from_date', '')
    to_date       = request.GET.get('to_date', '')
    cp_id         = request.GET.get('cp', '').strip()

    orders = (
        ServiceOrder_db.objects
        .filter(store=store, collection_point__isnull=False)
        .select_related('customer', 'service', 'collection_point')
        .prefetch_related('items__service')
        .order_by('-created_at')
    )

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
    if cp_id:
        orders = orders.filter(collection_point__id=cp_id)

    base_qs         = ServiceOrder_db.objects.filter(store=store, collection_point__isnull=False)
    total_revenue   = base_qs.aggregate(total=Sum('total_amount'))['total'] or 0
    total_orders    = base_qs.count()
    pending_count   = base_qs.filter(order_status='Pending').count()
    delivered_count = base_qs.filter(order_status='Delivered').count()

    collection_points = CollectionPoint_db.objects.filter(store=store, is_active=True)

    paginator   = Paginator(orders, 15)
    page_number = request.GET.get('page')
    orders      = paginator.get_page(page_number)

    return render(request, 'store/store_cp_orders.html', {
        'orders':            orders,
        'active_status':     active_status,
        'query':             query,
        'from_date':         from_date,
        'to_date':           to_date,
        'cp_id':             cp_id,
        'total_revenue':     total_revenue,
        'total_orders':      total_orders,
        'pending_count':     pending_count,
        'delivered_count':   delivered_count,
        'collection_points': collection_points,
    })


# ─────────────────────────────────────────────
# LIST  — /store/reviews/
# ─────────────────────────────────────────────
@store_login_required
def store_reviews(request):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    tab           = request.GET.get('tab', 'active')
    search        = request.GET.get('search', '').strip()
    rating_filter = request.GET.get('rating', '').strip()

    # Base: only reviews belonging to orders in this store
    base_qs = ServiceOrderReview_db.objects.filter(
        order__store=store
    ).select_related('customer', 'order', 'order_item__service')

    # ── Tab filter ────────────────────────────────────────────────────────
    if tab == 'hidden':
        qs = base_qs.filter(status='hidden')
    else:
        tab = 'active'
        qs  = base_qs.filter(status='active')

    # ── Search ────────────────────────────────────────────────────────────
    if search:
        qs = qs.filter(
            Q(customer__customer_name__icontains=search) |
            Q(order__order_id__icontains=search)         |
            Q(order__product_type__icontains=search)     |
            Q(review_text__icontains=search)
        )

    # ── Rating filter ─────────────────────────────────────────────────────
    if rating_filter == '3below':
        qs = qs.filter(rating__lte=3)
    elif rating_filter and rating_filter.isdigit():
        qs = qs.filter(rating=int(rating_filter))

    qs = qs.order_by('-created_at')

    # ── KPI stats (from ALL store reviews, not filtered) ──────────────────
    all_qs          = base_qs
    total_reviews   = all_qs.count()
    avg_rating      = all_qs.aggregate(a=Avg('rating'))['a'] or 0
    avg_rating      = round(avg_rating, 1)
    five_star       = all_qs.filter(rating=5).count()
    hidden_count    = all_qs.filter(status='hidden').count()
    published_count = all_qs.filter(status='active').count()

    # ── Star counts passed as individual vars — avoids needing get_item ───
    star5 = all_qs.filter(rating=5).count()
    star4 = all_qs.filter(rating=4).count()
    star3 = all_qs.filter(rating=3).count()
    star2 = all_qs.filter(rating=2).count()
    star1 = all_qs.filter(rating=1).count()

    # ── Pagination ────────────────────────────────────────────────────────
    paginator = Paginator(qs, 15)
    page_obj  = paginator.get_page(request.GET.get('page'))

    return render(request, 'store/store_reviews.html', {
        'reviews':         page_obj,
        'page_obj':        page_obj,
        'tab':             tab,
        'search':          search,
        'rating_filter':   rating_filter,
        # KPIs
        'total_reviews':   total_reviews,
        'avg_rating':      avg_rating,
        'five_star':       five_star,
        'hidden_count':    hidden_count,
        'published_count': published_count,
        # Star counts individually
        'star5': star5,
        'star4': star4,
        'star3': star3,
        'star2': star2,
        'star1': star1,
    })


# ─────────────────────────────────────────────
# DETAIL  — /store/reviews/<id>/
# ─────────────────────────────────────────────
@store_login_required
def store_review_detail(request, review_id):
    store_id = request.session.get('store_id')
    store    = Store_db.objects.get(id=store_id)

    review = get_object_or_404(
        ServiceOrderReview_db.objects.select_related(
            'customer', 'order', 'order_item__service',
            'order_item__service__category'
        ),
        id=review_id,
        order__store=store
    )

    other_reviews = ServiceOrderReview_db.objects.filter(
        customer=review.customer,
        order__store=store,
    ).exclude(id=review.id).select_related(
        'order', 'order_item__service'
    ).order_by('-created_at')

    all_orders = ServiceOrder_db.objects.filter(
        customer=review.customer,
        store=store,
    ).order_by('-created_at')

    return render(request, 'store/store_review_detail.html', {
        'review':        review,
        'other_reviews': other_reviews,
        'all_orders':    all_orders,
    })


def store_service_report(request):
    from app.models import ServiceOrderItem_db, Category_db, Store_db
    from decimal import Decimal

    store_id = request.session.get('store_id')
    if not store_id:
        return redirect('store_login')
    store = get_object_or_404(Store_db, id=store_id)

    # ── GET params ────────────────────────────────────────────────────────
    sort_by         = request.GET.get('sort_by',   'revenue').strip()
    search          = request.GET.get('search',    '').strip()
    category_filter = request.GET.get('category',  '').strip()
    start_date      = request.GET.get('start_date','').strip()
    end_date        = request.GET.get('end_date',  '').strip()

    # ── Base queryset: items belonging to this store ──────────────────────
    items_qs = ServiceOrderItem_db.objects.filter(
        order__store=store,
        service__isnull=False,
    )

    # ── Date filtering ────────────────────────────────────────────────────
    if start_date:
        items_qs = items_qs.filter(order__created_at__date__gte=start_date)
    if end_date:
        items_qs = items_qs.filter(order__created_at__date__lte=end_date)

    # ── Category filter ───────────────────────────────────────────────────
    if category_filter:
        items_qs = items_qs.filter(service__category__id=category_filter)

    # ── Search ────────────────────────────────────────────────────────────
    if search:
        items_qs = items_qs.filter(
            Q(service__service_name__icontains=search) |
            Q(service__category__category_name__icontains=search)
        )

    # ── Aggregate by service ──────────────────────────────────────────────
    services_qs = (
        items_qs
        .values(
            'service__id',
            'service__service_name',
            'service__category__category_name',
        )
        .annotate(
            total_orders  = Count('order', distinct=True),
            total_qty     = Count('id'),
            total_revenue = Sum('price'),
            avg_price     = Avg('price'),
        )
    )

    # ── Sort ──────────────────────────────────────────────────────────────
    sort_map = {
        'revenue':   '-total_revenue',
        'orders':    '-total_orders',
        'avg_price': '-avg_price',
    }
    services_qs = services_qs.order_by(sort_map.get(sort_by, '-total_revenue'))

    services = list(services_qs)

    # ── Revenue % for progress bar ────────────────────────────────────────
    max_rev = max((s['total_revenue'] or 0 for s in services), default=1)
    for s in services:
        rev = s['total_revenue'] or Decimal('0')
        s['revenue_pct'] = float(rev / max_rev * 100) if max_rev else 0

    # ── KPIs ──────────────────────────────────────────────────────────────
    total_revenue = sum(s['total_revenue'] or 0 for s in services)
    total_orders  = sum(s['total_orders']       for s in services)
    num_services  = len(services)

    avg_revenue_per_service = (total_revenue / num_services) if num_services else Decimal('0')

    top = services[0] if services else None
    top_service_name    = top['service__service_name'].capitalize() if top else '—'
    top_service_revenue = top['total_revenue'] or 0                 if top else 0

    kpis = {
        'total_revenue':           total_revenue,
        'total_orders':            total_orders,
        'avg_revenue_per_service': avg_revenue_per_service,
        'top_service_name':        top_service_name,
        'top_service_revenue':     top_service_revenue,
    }

    categories = Category_db.objects.filter(status='active').order_by('category_name')

    return render(request, 'store/store_service_report.html', {
        'services':        services,
        'kpis':            kpis,
        'categories':      categories,
        'sort_by':         sort_by,
        'search':          search,
        'category_filter': category_filter,
        'start_date':      start_date,
        'end_date':        end_date,
    })
