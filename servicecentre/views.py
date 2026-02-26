from django.shortcuts import render, redirect
from django.db.models import Sum, Count, Q
from django.utils import timezone
from datetime import timedelta
import json

from app.models import (
    ServiceCentre_db,
    Store_db,
    CollectionPoint_db,
    Customer_db,
    ServiceOrder_db,
    OrderStatusLog_db,
    CallLog_db,
    Service_db,
)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def sc_login_required(view_func):
    def wrapper(request, *args, **kwargs):
        if not request.session.get('sc_logged_in'):
            return redirect('sc_login')
        return view_func(request, *args, **kwargs)
    wrapper.__name__ = view_func.__name__
    return wrapper


def get_sc(request):
    """Returns the logged-in ServiceCentre_db object or None."""
    sc_id = request.session.get('sc_id')
    return ServiceCentre_db.objects.filter(id=sc_id).first()


def _sc_stores(sc):
    """All stores under this service centre."""
    return Store_db.objects.filter(service_centre=sc)


def _sc_collection_points(sc):
    """All collection points under this SC (directly or via its stores)."""
    stores = _sc_stores(sc)
    return (
        CollectionPoint_db.objects.filter(service_centre=sc) |
        CollectionPoint_db.objects.filter(store__in=stores)
    ).distinct()


def _sc_orders(sc):
    """All ServiceOrders that belong to stores under this SC."""
    stores = _sc_stores(sc)
    return ServiceOrder_db.objects.filter(store__in=stores)


def _date_range_from_period(period):
    """Returns (start_datetime, end_datetime) for the given period key."""
    now = timezone.now()
    mapping = {
        'today':         timedelta(days=1),
        'last_week':     timedelta(weeks=1),
        'last_15_days':  timedelta(days=15),
        'last_month':    timedelta(days=30),
        'last_3_months': timedelta(days=90),
        'last_6_months': timedelta(days=180),
        'last_year':     timedelta(days=365),
    }
    delta = mapping.get(period, timedelta(days=30))
    return now - delta, now


def _build_chart_data(orders_qs, period):
    """
    Groups orders by day/month and returns (labels_json, values_json)
    suitable for Chart.js.
    """
    from django.db.models.functions import TruncDay, TruncMonth

    trunc_fn = TruncMonth if period in ('last_6_months', 'last_year') else TruncDay
    date_fmt = '%b %Y'    if period in ('last_6_months', 'last_year') else '%d %b'

    rows = (
        orders_qs
        .annotate(bucket=trunc_fn('created_at'))
        .values('bucket')
        .annotate(revenue=Sum('total_amount'))
        .order_by('bucket')
    )
    labels = [r['bucket'].strftime(date_fmt) for r in rows]
    values = [float(r['revenue'] or 0)       for r in rows]
    return json.dumps(labels), json.dumps(values)


CHART_COLORS = [
    '#4dc9f6', '#f67019', '#f53794', '#537bc4',
    '#acc236', '#166a8f', '#00a950', '#8549ba',
]


# ─── Login / Logout ───────────────────────────────────────────────────────────

def sc_login(request):
    if request.session.get('sc_logged_in'):
        return redirect('sc_home')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()

        try:
            sc = ServiceCentre_db.objects.get(username=username, is_active=True)
        except ServiceCentre_db.DoesNotExist:
            return render(request, 'servicecentre/sc_login.html', {'error': True})

        if sc.password != password:
            return render(request, 'servicecentre/sc_login.html', {'error': True})

        if sc.status != 'active':
            return render(request, 'servicecentre/sc_login.html', {'inactive': True})

        request.session['sc_logged_in'] = True
        request.session['sc_id']        = sc.id
        request.session['sc_name']      = sc.service_centre_name or sc.service_centre_code
        request.session['sc_username']  = sc.username
        return redirect('sc_home')

    return render(request, 'servicecentre/sc_login.html')


def sc_logout(request):
    for key in ['sc_logged_in', 'sc_id', 'sc_name', 'sc_username']:
        request.session.pop(key, None)
    return redirect('sc_login')


# ─── Home ─────────────────────────────────────────────────────────────────────

@sc_login_required
def sc_home(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)
    orders = _sc_orders(sc)

    # Summary stats
    total_earnings         = orders.aggregate(s=Sum('total_amount'))['s'] or 0
    total_orders           = orders.count()
    completed_orders_count = orders.filter(order_status='Delivered').count()
    total_customers_count  = Customer_db.objects.filter(store__in=stores).count()

    # ServiceOrder_db is tied to stores only for now
    total_store_orders = total_orders
    total_cp_orders    = 0   # extend when CP order model is added

    # Top 5 stores by order count
    top_stores = (
        stores
        .annotate(order_count=Count('orders'))
        .order_by('-order_count')[:5]
    )

    # 10 most recent orders
    latest_orders = (
        orders
        .select_related('customer', 'store')
        .order_by('-created_at')[:10]
    )

    context = {
        'sc':                     sc,
        'total_earnings':         total_earnings,
        'total_orders':           total_orders,
        'total_store_orders':     total_store_orders,
        'total_cp_orders':        total_cp_orders,
        'completed_orders_count': completed_orders_count,
        'total_customers_count':  total_customers_count,
        'total_stores':           stores.count(),
        'total_collection_points': cps.count(),
        'top_stores':             top_stores,
        'latest_orders':          latest_orders,
    }
    return render(request, 'servicecentre/sc_home.html', context)


# ─── Analytics ────────────────────────────────────────────────────────────────

@sc_login_required
def sc_analytics(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    period = request.GET.get('period', 'last_month')
    start, end = _date_range_from_period(period)

    stores = _sc_stores(sc)

    # All orders in the selected period
    period_orders = (
        _sc_orders(sc)
        .filter(created_at__gte=start, created_at__lte=end)
    )

    total_sales       = period_orders.aggregate(s=Sum('total_amount'))['s'] or 0
    total_store_sales = total_sales   # CP orders not in model yet
    total_cp_sales    = 0

    # Line chart data
    chart_labels,       chart_values       = _build_chart_data(period_orders, period)
    store_chart_labels, store_chart_values = chart_labels, chart_values
    cp_chart_labels    = json.dumps([])
    cp_chart_values    = json.dumps([])

    # Top 5 customers by spend in this period
    top_customers = (
        Customer_db.objects
        .filter(
            store__in=stores,
            orders__created_at__gte=start,
            orders__created_at__lte=end,
        )
        .annotate(total_spent=Sum('orders__total_amount'))
        .order_by('-total_spent')[:5]
    )

    # Top stores donut
    top_stores_qs = (
        stores
        .filter(orders__created_at__gte=start, orders__created_at__lte=end)
        .annotate(sales=Sum('orders__total_amount'))
        .filter(sales__isnull=False)
        .order_by('-sales')[:5]
    )
    store_labels = json.dumps([s.store_name for s in top_stores_qs])
    store_values = json.dumps([float(s.sales or 0) for s in top_stores_qs])
    store_colors = json.dumps(CHART_COLORS[:top_stores_qs.count()])

    # CP donut — placeholder
    cp_labels = json.dumps([])
    cp_values = json.dumps([])
    cp_colors = json.dumps([])

    context = {
        'sc':                  sc,
        'current_period':      period,
        'total_sales':         total_sales,
        'total_store_sales':   total_store_sales,
        'total_cp_sales':      total_cp_sales,
        'chart_labels':        chart_labels,
        'chart_values':        chart_values,
        'store_chart_labels':  store_chart_labels,
        'store_chart_values':  store_chart_values,
        'cp_chart_labels':     cp_chart_labels,
        'cp_chart_values':     cp_chart_values,
        'top_customers':       top_customers,
        'store_labels':        store_labels,
        'store_values':        store_values,
        'store_colors':        store_colors,
        'cp_labels':           cp_labels,
        'cp_values':           cp_values,
        'cp_colors':           cp_colors,
    }
    return render(request, 'servicecentre/sc_analytics.html', context)


# ─── Stores ───────────────────────────────────────────────────────────────────

@sc_login_required
def sc_stores(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = (
        _sc_stores(sc)
        .annotate(collection_points_count=Count('collection_points'))
        .order_by('-created_at')
    )
    return render(request, 'servicecentre/sc_stores.html', {'sc': sc, 'stores': stores})


# ─── Collection Points ────────────────────────────────────────────────────────

@sc_login_required
def sc_collection_points(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    collection_points = _sc_collection_points(sc).order_by('-created_at')

    return render(request, 'servicecentre/sc_collection_points.html', {
        'sc':                sc,
        'collection_points': collection_points,
    })


# ─── All Orders ───────────────────────────────────────────────────────────────

@sc_login_required
def sc_all_orders(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    orders = _sc_orders(sc).select_related('customer', 'store', 'service')

    # Filters
    status    = request.GET.get('status', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()

    if status:
        orders = orders.filter(order_status=status)
    if date_from:
        orders = orders.filter(created_at__date__gte=date_from)
    if date_to:
        orders = orders.filter(created_at__date__lte=date_to)

    orders = orders.order_by('-created_at')

    context = {
        'sc':              sc,
        'orders':          orders,
        'total_orders':    orders.count(),
        'pending_orders':  orders.filter(order_status='Pending').count(),
        'completed_orders': orders.filter(order_status='Delivered').count(),
        'cancelled_orders': orders.filter(order_status='Cancelled').count(),
    }
    return render(request, 'servicecentre/sc_all_orders.html', context)


# ─── Store Orders ─────────────────────────────────────────────────────────────

@sc_login_required
def sc_store_orders(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    orders = _sc_orders(sc).select_related('customer', 'store', 'service')

    # Filters
    store_id  = request.GET.get('store', '').strip()
    status    = request.GET.get('status', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()

    if store_id:
        orders = orders.filter(store_id=store_id)
    if status:
        orders = orders.filter(order_status=status)
    if date_from:
        orders = orders.filter(created_at__date__gte=date_from)
    if date_to:
        orders = orders.filter(created_at__date__lte=date_to)

    orders = orders.order_by('-created_at')

    return render(request, 'servicecentre/sc_store_orders.html', {
        'sc':     sc,
        'stores': stores,
        'orders': orders,
    })

@sc_login_required
def sc_scan(request):
    """Dedicated QR scan page for service centre."""
    return render(request, 'servicecentre/sc_scan.html')


@sc_login_required
def sc_scan_lookup(request):
    """
    AJAX lookup for SC scan page.
    GET /servicecentre/scan/lookup/?barcode=TAG-001
    
    Responses:
        { status: 'found',     order_id, redirect_url }
        { status: 'no_order',  barcode }
        { status: 'not_found' }
    """
    from urllib.parse import urlparse, parse_qs
    from django.http import JsonResponse
    from app.models import Scanner_db

    raw = request.GET.get('barcode', '').strip()
    if not raw:
        return JsonResponse({'status': 'not_found'})

    # Extract barcode from full URL if scanner sends one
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
        barcode = raw.strip()

    # Verify the scanner exists
    try:
        scanner = Scanner_db.objects.select_related('current_order').get(
            scanner_label=barcode
        )
    except Scanner_db.DoesNotExist:
        return JsonResponse({'status': 'not_found'})

    # Scanner found — check if it has a linked order
    if scanner.current_order:
        order = scanner.current_order

        # Also verify this order belongs to a store under this SC
        sc = get_sc(request)
        if sc:
            stores = _sc_stores(sc)
            if not stores.filter(id=order.store_id).exists():
                return JsonResponse({
                    'status':  'not_found',
                    'message': 'Order does not belong to your service centre.'
                })

        return JsonResponse({
            'status':       'found',
            'order_id':     order.order_id,
            'redirect_url': f'/servicecentre/orders/{order.pk}/',
        })

    # Scanner exists but no order linked
    return JsonResponse({
        'status':  'no_order',
        'barcode': barcode,
    })
# ─── Collection Point Orders ──────────────────────────────────────────────────

@sc_login_required
def sc_cp_orders(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    collection_points = _sc_collection_points(sc)

    # ServiceOrder_db links to Store, not CollectionPoint.
    # Pass empty queryset — extend this when CP orders are added to the model.
    orders = ServiceOrder_db.objects.none()

    return render(request, 'servicecentre/sc_cp_orders.html', {
        'sc':                sc,
        'collection_points': collection_points,
        'orders':            orders,
    })


# ─── Order Detail ─────────────────────────────────────────────────────────────

# In your servicecentre/views.py:
# 1. Add to imports at top:
#       from app.models import OrderStatusLog_db, CallLog_db
# 2. Replace your sc_order_detail function with this:

@sc_login_required
def sc_order_detail(request, pk):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    order = (
        ServiceOrder_db.objects
        .filter(store__in=stores, pk=pk)
        .select_related('customer', 'store', 'service', 'service__category')
        .first()
    )
    if not order:
        return redirect('sc_all_orders')

    # ── POST ─────────────────────────────────────────────────────────────────
    if request.method == 'POST':
        action = request.POST.get('action', '')

        if action == 'update_status':
            new_order_status   = request.POST.get('order_status', '').strip()
            new_payment_status = request.POST.get('payment_status', '').strip()
            advance_amount     = request.POST.get('advance_amount', '0').strip() or '0'
            notes              = request.POST.get('notes', '').strip()

            if new_order_status in dict(ServiceOrder_db.STATUS_CHOICES):
                order.order_status = new_order_status

            if new_payment_status in dict(ServiceOrder_db.PAYMENT_STATUS_CHOICES):
                order.payment_status = new_payment_status
                if new_payment_status == 'Advance':
                    try:
                        order.advance_amount = float(advance_amount)
                    except ValueError:
                        pass

            if notes:
                order.notes = notes

            order.save()

            OrderStatusLog_db.objects.create(
                order          = order,
                order_status   = order.order_status,
                payment_status = order.payment_status,
                note           = notes or None,
                updated_by     = request.session.get('sc_name', 'Service Centre'),
            )

        elif action == 'log_call':
            call_status = request.POST.get('call_status', '').strip()
            if call_status in dict(CallLog_db.CALL_STATUS_CHOICES):
                CallLog_db.objects.create(
                    order       = order,
                    call_status = call_status,
                    called_by   = request.session.get('sc_name', 'Service Centre'),
                )

        return redirect('sc_order_detail', pk=pk)

    # ── Build items ───────────────────────────────────────────────────────────
    order_items = list(order.items.select_related('service', 'service__category'))

    if not order_items:
        # Fallback synthetic item for orders created before ServiceOrderItem_db existed
        class _Item:
            def __init__(self, o):
                self.service     = o.service
                self.price       = o.total_amount
                self.quantity    = 1
                self.total_price = o.total_amount
                self.notes       = o.special_instructions
        order_items = [_Item(order)]

    # ── Amounts ───────────────────────────────────────────────────────────────
    subtotal        = sum(item.total_price for item in order_items)
    
    delivery_charge = order.delivery_charge
    grand_total     = order.grand_total
    amount_paid     = order.amount_paid
    balance_due     = order.balance_due

    # ── Logs ──────────────────────────────────────────────────────────────────
    status_logs = order.status_logs.order_by('-created_at')
    call_logs   = order.call_logs.order_by('-called_at')

    return render(request, 'servicecentre/sc_order_detail.html', {
        'sc':                  sc,
        'order':               order,
        'order_items':         order_items,
        'status_logs':         status_logs,
        'call_logs':           call_logs,
        'call_status_choices': CallLog_db.CALL_STATUS_CHOICES,
        'subtotal':            subtotal,
        'delivery_charge':     delivery_charge,
        'grand_total':         grand_total,
        'amount_paid':         amount_paid,
        'balance_due':         balance_due,
    })

# ─── Customers ────────────────────────────────────────────────────────────────

@sc_login_required
def sc_customers(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)

    customers = (
        Customer_db.objects
        .filter(store__in=stores)
        .annotate(order_count=Count('orders'))
        .order_by('-created_at')
    )

    return render(request, 'servicecentre/sc_customers.html', {
        'sc':        sc,
        'customers': customers,
    })


# ─── Reviews ──────────────────────────────────────────────────────────────────

@sc_login_required
def sc_reviews(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    # No Review model in current schema — pass empty list
    reviews = []

    return render(request, 'servicecentre/sc_reviews.html', {
        'sc':      sc,
        'reviews': reviews,
    })


# ─── Reports ──────────────────────────────────────────────────────────────────

@sc_login_required
def sc_order_report(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    orders = _sc_orders(sc).select_related('customer', 'store', 'service')

    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()
    status    = request.GET.get('status', '').strip()

    if date_from:
        orders = orders.filter(created_at__date__gte=date_from)
    if date_to:
        orders = orders.filter(created_at__date__lte=date_to)
    if status:
        orders = orders.filter(order_status=status)

    orders = orders.order_by('-created_at')

    context = {
        'sc':           sc,
        'orders':       orders,
        'total_revenue': orders.aggregate(s=Sum('total_amount'))['s'] or 0,
        'total_count':  orders.count(),
        'delivered':    orders.filter(order_status='Delivered').count(),
        'pending':      orders.filter(order_status='Pending').count(),
        'cancelled':    orders.filter(order_status='Cancelled').count(),
        'date_from':    date_from,
        'date_to':      date_to,
        'status':       status,
    }
    return render(request, 'servicecentre/sc_order_report.html', context)


@sc_login_required
def sc_customer_report(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)

    customers = (
        Customer_db.objects
        .filter(store__in=stores)
        .annotate(
            order_count=Count('orders'),
            total_spent=Sum('orders__total_amount'),
        )
        .order_by('-total_spent')
    )

    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()

    if date_from:
        customers = customers.filter(created_at__date__gte=date_from)
    if date_to:
        customers = customers.filter(created_at__date__lte=date_to)
    repeat_customers = customers.filter(order_count__gt=1).count()
    context = {
        'sc':              sc,
        'customers':       customers,
        'total_customers': customers.count(),
        'total_revenue':   customers.aggregate(s=Sum('total_spent'))['s'] or 0,
        'date_from':       date_from,
        'date_to':         date_to,
        'repeat_customers': repeat_customers,
    }
    return render(request, 'servicecentre/sc_customer_report.html', context)


@sc_login_required
def sc_product_report(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)

    # Group by product type + service to simulate a product-level sales report
    items = (
        ServiceOrder_db.objects
        .filter(store__in=stores)
        .values(
            'product_type',
            'service__service_name',
            'service__category__category_name',
        )
        .annotate(
            total_qty=Count('id'),
            total_revenue=Sum('total_amount'),
        )
        .order_by('-total_revenue')
    )

    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()

    if date_from:
        items = items.filter(created_at__date__gte=date_from)
    if date_to:
        items = items.filter(created_at__date__lte=date_to)

    context = {
        'sc':          sc,
        'items':       items,
        'grand_total': items.aggregate(s=Sum('total_revenue'))['s'] or 0,
        'grand_qty':   items.aggregate(q=Sum('total_qty'))['q'] or 0,
        'date_from':   date_from,
        'date_to':     date_to,
    }
    return render(request, 'servicecentre/sc_product_report.html', context)


# ─── Profile ──────────────────────────────────────────────────────────────────

@sc_login_required
def sc_profile(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    success = False
    error   = None

    if request.method == 'POST':
        action = request.POST.get('action', 'profile')

        if action == 'profile':
            sc.service_centre_name = request.POST.get('service_centre_name', sc.service_centre_name).strip()
            sc.operator_full_name  = request.POST.get('operator_full_name',  sc.operator_full_name).strip()
            sc.operator_phone      = request.POST.get('operator_phone',      sc.operator_phone).strip()
            sc.operator_email      = request.POST.get('operator_email',      sc.operator_email).strip()
            sc.location            = request.POST.get('location',            sc.location).strip()
            sc.address             = request.POST.get('address',             sc.address or '').strip()
            sc.save()
            request.session['sc_name'] = sc.service_centre_name or sc.service_centre_code
            success = True

        elif action == 'password':
            current = request.POST.get('current_password', '').strip()
            new_pw  = request.POST.get('new_password', '').strip()
            confirm = request.POST.get('confirm_password', '').strip()

            if sc.password != current:
                error = 'Current password is incorrect.'
            elif new_pw != confirm:
                error = 'New passwords do not match.'
            elif len(new_pw) < 6:
                error = 'Password must be at least 6 characters.'
            else:
                sc.password = new_pw
                sc.save()
                success = True

    return render(request, 'servicecentre/sc_profile.html', {
        'sc':      sc,
        'success': success,
        'error':   error,
    })