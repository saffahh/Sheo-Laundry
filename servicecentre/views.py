from django.shortcuts import render, redirect
from django.db.models import Sum, Count, Q
from django.utils import timezone
from datetime import timedelta
from django.core.paginator import Paginator
import json
from django.contrib import messages
from decimal import Decimal

from app.models import *


# ─── Helpers ──────────────────────────────────────────────────────────────────

def sc_login_required(view_func):
    def wrapper(request, *args, **kwargs):
        if not request.session.get('sc_logged_in'):
            return redirect('sc_login')
        return view_func(request, *args, **kwargs)
    wrapper.__name__ = view_func.__name__
    return wrapper


def get_sc(request):
    sc_id = request.session.get('sc_id')
    return ServiceCentre_db.objects.filter(id=sc_id).first()


def _sc_stores(sc):
    return Store_db.objects.filter(service_centre=sc)


def _sc_collection_points(sc):
    stores = _sc_stores(sc)
    return (
        CollectionPoint_db.objects.filter(service_centre=sc) |
        CollectionPoint_db.objects.filter(store__in=stores)
    ).distinct()


def _sc_orders(sc):
    stores = _sc_stores(sc)
    cps = _sc_collection_points(sc)
    return ServiceOrder_db.objects.filter(
        Q(store__in=stores) | Q(collection_point__in=cps)
    ).distinct()


def _date_range_from_period(period):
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
    return now - mapping.get(period, timedelta(days=30)), now


def _build_chart_data(orders_qs, period):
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
    return (
        json.dumps([r['bucket'].strftime(date_fmt) for r in rows]),
        json.dumps([float(r['revenue'] or 0) for r in rows]),
    )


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

    # ── KPI Cards ──────────────────────────────────────────────────────────
    total_orders           = orders.count()
    total_earnings         = orders.aggregate(s=Sum('total_amount'))['s'] or 0
    completed_orders_count = orders.filter(order_status='Delivered').count()
    total_customers_count  = Customer_db.objects.filter(
        Q(store__in=stores) | Q(orders__collection_point__in=cps)
    ).distinct().count()

    # Store vs CP orders (all time)
    total_store_orders = orders.filter(collection_point__isnull=True).count()
    total_cp_orders    = orders.filter(collection_point__isnull=False).count()

    # ── Weekly comparisons ─────────────────────────────────────────────────
    this_week_start = timezone.now() - timedelta(days=7)
    last_week_start = timezone.now() - timedelta(days=14)

    week_ago         = timezone.now() - timedelta(days=7)
    new_orders_count = orders.filter(order_status='Pending').count()
    new_store_orders = orders.filter(
        collection_point__isnull=True,
        created_at__gte=week_ago
    ).count()
    new_cp_orders    = orders.filter(
        collection_point__isnull=False,
        created_at__gte=week_ago
    ).count()

    this_week_earn = orders.filter(
        created_at__gte=this_week_start
    ).aggregate(s=Sum('total_amount'))['s'] or 0

    last_week_earn = orders.filter(
        created_at__gte=last_week_start,
        created_at__lt=this_week_start
    ).aggregate(s=Sum('total_amount'))['s'] or 0

    earning_growth = (
        round(((this_week_earn - last_week_earn) / last_week_earn) * 100, 1)
        if last_week_earn and last_week_earn > 0 else 0
    )

    new_cust_this = Customer_db.objects.filter(
        Q(store__in=stores) | Q(orders__collection_point__in=cps),
        created_at__gte=this_week_start
    ).distinct().count()

    new_cust_last = Customer_db.objects.filter(
        Q(store__in=stores) | Q(orders__collection_point__in=cps),
        created_at__gte=last_week_start,
        created_at__lt=this_week_start
    ).distinct().count()

    customer_growth = (
        round(((new_cust_this - new_cust_last) / new_cust_last) * 100, 1)
        if new_cust_last and new_cust_last > 0 else 0
    )

    # ── Order status breakdown ─────────────────────────────────────────────
    pending_count    = orders.filter(order_status='Pending').count()
    processing_count = orders.filter(order_status='Processing').count()
    delivered_count  = orders.filter(order_status='Delivered').count()
    cancelled_count  = orders.filter(order_status='Cancelled').count()

    def pct(n):
        return round(n / total_orders * 100, 1) if total_orders else 0

    order_status_percent = {
        'pending':    pct(pending_count),
        'processing': pct(processing_count),
        'delivered':  pct(delivered_count),
        'cancelled':  pct(cancelled_count),
    }

    # ── Weekly sales chart (Mon–Sun) ───────────────────────────────────────
    from django.db.models.functions import TruncDay
    today = timezone.now().date()
    weekly_rows = (
        orders.filter(created_at__gte=this_week_start)
        .annotate(day=TruncDay('created_at'))
        .values('day')
        .annotate(revenue=Sum('total_amount'))
        .order_by('day')
    )
    daily_map  = {row['day'].strftime('%a'): float(row['revenue'] or 0) for row in weekly_rows}
    chart_data = [daily_map.get(d, 0) for d in ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']]

    # ── Top stores ─────────────────────────────────────────────────────────
    top_stores = stores.annotate(order_count=Count('orders')).order_by('-order_count')[:5]

    # ── Latest orders (store + CP) ─────────────────────────────────────────
    latest_orders = (
        orders
        .select_related('customer', 'store', 'collection_point')
        .order_by('-created_at')[:5]
    )
    for o in latest_orders:
        o.total = o.total_amount

    context = {
        'sc':                      sc,
        'total_earnings':          this_week_earn,
        'earning_growth':          earning_growth,
        'total_store_orders':      total_store_orders,
        'total_cp_orders':         total_cp_orders,
        'new_orders_count':        new_orders_count,
        'completed_orders_count':  completed_orders_count,
        'new_store_orders':        new_store_orders,
        'new_cp_orders':           new_cp_orders,
        'total_customers_count':   total_customers_count,
        'customer_growth':         customer_growth,
        'total_orders':            total_orders,
        'order_status_percent':    order_status_percent,
        'chart_data':              json.dumps(chart_data),
        'top_stores':              top_stores,
        'latest_orders':           latest_orders,
        'total_stores':            stores.count(),
        'total_collection_points': cps.count(),
    }
    return render(request, 'servicecentre/sc_home.html', context)

# ─── Analytics ────────────────────────────────────────────────────────────────

@sc_login_required
def sc_analytics(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    period = request.GET.get('period', 'last_week')
    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)

    # Date range
    today = timezone.now().date()
    if period == 'today':
        start_date = today
        chart_days = 1
    elif period == 'last_week':
        start_date = today - timedelta(days=7)
        chart_days = 7
    elif period == 'last_15_days':
        start_date = today - timedelta(days=15)
        chart_days = 15
    elif period == 'last_3_months':
        start_date = today - timedelta(days=90)
        chart_days = 90
    elif period == 'last_6_months':
        start_date = today - timedelta(days=180)
        chart_days = 180
    elif period == 'last_year':
        start_date = today - timedelta(days=365)
        chart_days = 365
    else:
        period     = 'last_month'
        start_date = today - timedelta(days=30)
        chart_days = 30

    # Base querysets
    all_orders   = _sc_orders(sc).filter(created_at__date__gte=start_date, created_at__date__lte=today)
    store_orders = all_orders.filter(collection_point__isnull=True)
    cp_orders    = all_orders.filter(collection_point__isnull=False)

    # KPIs
    total_sales    = all_orders.aggregate(s=Sum('total_amount'))['s']   or 0
    total_store_sales = store_orders.aggregate(s=Sum('total_amount'))['s'] or 0
    total_cp_sales    = cp_orders.aggregate(s=Sum('total_amount'))['s']    or 0

    total_orders_count  = all_orders.count()
    store_orders_count  = store_orders.count()
    cp_orders_count     = cp_orders.count()

    pending_count    = all_orders.filter(order_status='Pending').count()
    processing_count = all_orders.filter(order_status='Processing').count()
    shipped_count    = all_orders.filter(order_status='Shipped').count()
    delivered_count  = all_orders.filter(order_status='Delivered').count()
    cancelled_count  = all_orders.filter(order_status='Cancelled').count()

    # Top customers
    top_customers = (
        Customer_db.objects
        .filter(
            Q(store__in=stores) | Q(orders__collection_point__in=cps)
        )
        .filter(orders__created_at__date__gte=start_date)
        .annotate(total_spent=Sum('orders__total_amount'))
        .order_by('-total_spent')
        .distinct()[:5]
    )

    # Top services
    top_services = (
        ServiceOrderItem_db.objects
        .filter(order__in=all_orders, service__isnull=False)
        .values('service__service_name')
        .annotate(order_count=Count('id'))
        .order_by('-order_count')[:5]
    )

    # Chart data
    chart_dates   = []
    chart_totals  = []
    store_totals  = []
    cp_totals     = []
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
        end_d     = min(d + timedelta(days=step - 1), today)
        day_all   = _sc_orders(sc).filter(created_at__date__gte=d, created_at__date__lte=end_d)
        day_store = day_all.filter(collection_point__isnull=True)
        day_cp    = day_all.filter(collection_point__isnull=False)
        new_custs = Customer_db.objects.filter(
            Q(store__in=stores) | Q(orders__collection_point__in=cps),
            created_at__date__gte=d,
            created_at__date__lte=end_d,
        ).distinct().count()

        chart_dates.append(d.strftime(fmt))
        chart_totals.append(float(day_all.aggregate(t=Sum('total_amount'))['t'] or 0))
        store_totals.append(float(day_store.aggregate(t=Sum('total_amount'))['t'] or 0))
        cp_totals.append(float(day_cp.aggregate(t=Sum('total_amount'))['t'] or 0))
        order_data.append(day_all.count())
        customer_data.append(new_custs)
        d += timedelta(days=step)

    # Top stores donut
    top_stores_qs = (
        stores
        .filter(orders__created_at__date__gte=start_date)
        .annotate(sales=Sum('orders__total_amount'))
        .filter(sales__isnull=False)
        .order_by('-sales')[:5]
    )

    # Top CPs donut
    top_cps_qs = (
        cps
        .filter(orders__created_at__date__gte=start_date)
        .annotate(sales=Sum('orders__total_amount'))
        .filter(sales__isnull=False)
        .order_by('-sales')[:5]
    )

    context = {
        'sc':                  sc,
        'current_period':      period,
        # KPIs
        'total_sales':         total_sales,
        'total_store_sales':   total_store_sales,
        'total_cp_sales':      total_cp_sales,
        'total_orders_count':  total_orders_count,
        'store_orders_count':  store_orders_count,
        'cp_orders_count':     cp_orders_count,
        # Order status
        'pending_count':       pending_count,
        'processing_count':    processing_count,
        'shipped_count':       shipped_count,
        'delivered_count':     delivered_count,
        'cancelled_count':     cancelled_count,
        # Top lists
        'top_customers':       top_customers,
        'top_services':        top_services,
        # Chart JSON
        'chart_dates_json':    json.dumps(chart_dates),
        'chart_totals_json':   json.dumps(chart_totals),
        'store_chart_json':    json.dumps(store_totals),
        'cp_chart_json':       json.dumps(cp_totals),
        'order_data_json':     json.dumps(order_data),
        'customer_data_json':  json.dumps(customer_data),
        'status_labels_json':  json.dumps(['Pending', 'Processing', 'Shipped', 'Delivered', 'Cancelled']),
        'status_values_json':  json.dumps([pending_count, processing_count, shipped_count, delivered_count, cancelled_count]),
        'service_labels_json': json.dumps([s['service__service_name'].capitalize() for s in top_services]),
        'service_values_json': json.dumps([s['order_count'] for s in top_services]),
        'top_customer_labels_json': json.dumps([c.customer_name for c in top_customers]),
        'top_customer_values_json': json.dumps([float(c.total_spent or 0) for c in top_customers]),
        'store_labels':        json.dumps([s.store_name for s in top_stores_qs]),
        'store_values':        json.dumps([float(s.sales or 0) for s in top_stores_qs]),
        'store_colors':        json.dumps(CHART_COLORS[:top_stores_qs.count()]),
        'cp_labels':           json.dumps([c.collection_point_name for c in top_cps_qs]),
        'cp_values':           json.dumps([float(c.sales or 0) for c in top_cps_qs]),
        'cp_colors':           json.dumps(CHART_COLORS[:top_cps_qs.count()]),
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


# ─── Store Detail ─────────────────────────────────────────────────────────────

@sc_login_required
def sc_store_detail(request, store_id):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    store = _sc_stores(sc).filter(pk=store_id).first()
    if not store:
        return redirect('sc_stores')

    if request.GET.get('export') == 'csv':
        import csv
        from django.http import HttpResponse
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="{store.store_code}_orders.csv"'
        writer = csv.writer(response)
        writer.writerow(['Order ID', 'Customer', 'Payment Status', 'Total', 'Amount Paid', 'Balance Due', 'Date'])
        for o in ServiceOrder_db.objects.filter(store=store).select_related('customer').order_by('-created_at'):
            writer.writerow([
                o.order_id,
                o.customer.customer_name if o.customer else 'Guest',
                o.payment_status,
                o.total_amount,
                o.amount_paid,
                o.balance_due,
                o.created_at.strftime('%Y-%m-%d'),
            ])
        return response

    store_orders_qs = (
        ServiceOrder_db.objects
        .filter(store=store)
        .select_related('customer')
        .order_by('-created_at')
    )

    order_list = []
    for o in store_orders_qs:
        o.total = o.total_amount
        o.date  = o.created_at
        order_list.append(o)

    paginator   = Paginator(order_list, 20)
    orders      = paginator.get_page(request.GET.get('page', 1))

    all_store_orders = ServiceOrder_db.objects.filter(store=store)
    total_revenue    = all_store_orders.aggregate(s=Sum('total_amount'))['s'] or 0
    total_orders     = all_store_orders.count()
    pending_count    = all_store_orders.filter(order_status='Pending').count()
    delivered_count  = all_store_orders.filter(order_status='Delivered').count()
    cancelled_count  = all_store_orders.filter(order_status='Cancelled').count()
    total_customers  = Customer_db.objects.filter(store=store).count()
    collection_points = store.collection_points.all()

    return render(request, 'servicecentre/sc_store_detail.html', {
        'sc':                sc,
        'store':             store,
        'orders':            orders,
        'total_revenue':     total_revenue,
        'total_orders':      total_orders,
        'pending_count':     pending_count,
        'delivered_count':   delivered_count,
        'cancelled_count':   cancelled_count,
        'total_customers':   total_customers,
        'collection_points': collection_points,
    })


# ─── Collection Points ────────────────────────────────────────────────────────

@sc_login_required
def sc_collection_points(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    return render(request, 'servicecentre/sc_collection_points.html', {
        'sc':                sc,
        'collection_points': _sc_collection_points(sc).order_by('-created_at'),
    })


# ─── Collection Point Detail ──────────────────────────────────────────────────

@sc_login_required
def sc_cp_detail(request, cp_id):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    cp = _sc_collection_points(sc).filter(pk=cp_id).first()
    if not cp:
        return redirect('sc_collection_points')

    # ── Orders placed at this specific Collection Point ────────────────────────
    # All orders are in ServiceOrder_db. collection_point FK is set when the order
    # was created from a CP. NULL = store order (not shown here).
    cp_orders_qs = (
        ServiceOrder_db.objects
        .filter(collection_point=cp)
        .select_related('customer', 'store', 'service')
        .order_by('-created_at')
    )

    # ── CSV export ─────────────────────────────────────────────────────────────
    if request.GET.get('export') == 'csv':
        import csv
        from django.http import HttpResponse
        response = HttpResponse(content_type='text/csv')
        cp_name  = cp.collection_point_name or f'cp_{cp_id}'
        response['Content-Disposition'] = f'attachment; filename="{cp_name}_orders.csv"'
        writer = csv.writer(response)
        writer.writerow(['Order ID', 'Customer', 'Status', 'Payment', 'Total', 'Balance', 'Date'])
        for o in cp_orders_qs:
            writer.writerow([
                o.order_id,
                o.customer.customer_name if o.customer else '—',
                o.order_status,
                o.payment_status,
                o.total_amount,
                o.balance_due,
                o.created_at.strftime('%Y-%m-%d'),
            ])
        return response

    # ── Paginate ───────────────────────────────────────────────────────────────
    paginator = Paginator(cp_orders_qs, 20)
    orders    = paginator.get_page(request.GET.get('page'))

    # ── Stats ──────────────────────────────────────────────────────────────────
    total_revenue   = cp_orders_qs.aggregate(s=Sum('total_amount'))['s'] or 0
    total_orders    = cp_orders_qs.count()
    pending_count   = cp_orders_qs.filter(order_status='Pending').count()
    delivered_count = cp_orders_qs.filter(order_status='Delivered').count()
    cancelled_count = cp_orders_qs.filter(order_status='Cancelled').count()
    total_customers = (
        cp_orders_qs
        .exclude(customer__isnull=True)
        .values('customer')
        .distinct()
        .count()
    )

    return render(request, 'servicecentre/sc_collection_point_detail.html', {
        'sc':               sc,
        'cp':               cp,
        'orders':           orders,
        'total_revenue':    total_revenue,
        'total_orders':     total_orders,
        'pending_count':    pending_count,
        'delivered_count':  delivered_count,
        'cancelled_count':  cancelled_count,
        'total_customers':  total_customers,
    })





# ─── All Orders ───────────────────────────────────────────────────────────────

@sc_login_required
def sc_all_orders(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    active_status = request.GET.get('status', 'all')
    date_from     = request.GET.get('date_from', '')
    date_to       = request.GET.get('date_to', '')
    query         = request.GET.get('q', '')

    orders = _sc_orders(sc).select_related(
        'customer', 'store', 'service', 'collection_point'
    )

    if active_status and active_status != 'all':
        orders = orders.filter(order_status=active_status)
    if date_from:
        orders = orders.filter(created_at__date__gte=date_from)
    if date_to:
        orders = orders.filter(created_at__date__lte=date_to)
    if query:
        orders = orders.filter(
            Q(order_id__icontains=query)                              |
            Q(customer__customer_name__icontains=query)               |
            Q(customer__phone__icontains=query)                       |
            Q(store__store_name__icontains=query)                     |
            Q(collection_point__collection_point_name__icontains=query)
        )

    orders  = orders.order_by('-created_at')
    all_qs  = _sc_orders(sc)

    context = {
        'sc':               sc,
        'orders':           orders,
        'active_status':    active_status,
        'query':            query,
        'date_from':        date_from,
        'date_to':          date_to,
        'total_orders':     all_qs.count(),
        'pending_orders':   all_qs.filter(order_status='Pending').count(),
        'completed_orders': all_qs.filter(order_status='Delivered').count(),
        'cancelled_orders': all_qs.filter(order_status='Cancelled').count(),
        'status_choices':   ServiceOrder_db.STATUS_CHOICES,
    }
    return render(request, 'servicecentre/sc_all_orders.html', context)
# ─── Store Orders ─────────────────────────────────────────────────────────────

@sc_login_required
def sc_store_orders(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    stores = _sc_stores(sc)
    orders = _sc_orders(sc).filter(
        collection_point__isnull=True  # ← store orders only
    ).select_related('customer', 'store', 'service')
    
    store_id  = request.GET.get('store', '').strip()
    status    = request.GET.get('status', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()
    
    if store_id:  orders = orders.filter(store_id=store_id)
    if status:    orders = orders.filter(order_status=status)
    if date_from: orders = orders.filter(created_at__date__gte=date_from)
    if date_to:   orders = orders.filter(created_at__date__lte=date_to)
    
    return render(request, 'servicecentre/sc_store_orders.html', {
        'sc': sc, 'stores': stores, 'orders': orders.order_by('-created_at'),
    })


# ─── Scan ─────────────────────────────────────────────────────────────────────

@sc_login_required
def sc_scan(request):
    return render(request, 'servicecentre/sc_scan.html')


@sc_login_required
def sc_scan_lookup(request):
    from urllib.parse import urlparse, parse_qs
    from django.http import JsonResponse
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
        barcode = raw.strip()
    try:
        scanner = Scanner_db.objects.select_related('current_order').get(scanner_label=barcode)
    except Scanner_db.DoesNotExist:
        return JsonResponse({'status': 'not_found'})
    if scanner.current_order:
        order = scanner.current_order
        sc = get_sc(request)
        if sc and not _sc_stores(sc).filter(id=order.store_id).exists():
            return JsonResponse({'status': 'not_found', 'message': 'Order does not belong to your service centre.'})
        return JsonResponse({
            'status':       'found',
            'order_id':     order.order_id,
            'redirect_url': f'/servicecentre/orders/{order.pk}/',
        })
    return JsonResponse({'status': 'no_order', 'barcode': barcode})


# ─── Collection Point Orders ──────────────────────────────────────────────────

# Replace the sc_cp_orders view in your sc_views.py with this:

@sc_login_required
def sc_cp_orders(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    cps = _sc_collection_points(sc)

    # Base queryset: all orders placed through any CP under this SC
    orders = (
        ServiceOrder_db.objects
        .filter(collection_point__in=cps)
        .select_related('customer', 'store', 'collection_point')
        .order_by('-created_at')
    )

    # ── Filters ───────────────────────────────────────────────────────────
    cp_id     = request.GET.get('cp', '').strip()
    status    = request.GET.get('status', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()

    if cp_id:     orders = orders.filter(collection_point_id=cp_id)
    if status:    orders = orders.filter(order_status=status)
    if date_from: orders = orders.filter(created_at__date__gte=date_from)
    if date_to:   orders = orders.filter(created_at__date__lte=date_to)

    return render(request, 'servicecentre/sc_cp_orders.html', {
        'sc':                sc,
        'collection_points': cps,
        'orders':            orders,
    })

# ─── Order Detail ─────────────────────────────────────────────────────────────

@sc_login_required
def sc_order_detail(request, pk):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
 
    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)
 
    order = (
        ServiceOrder_db.objects
        .filter(
            Q(store__in=stores) | Q(collection_point__in=cps)
        )
        .filter(pk=pk)
        .select_related('customer', 'store', 'service', 'service__category')
        .prefetch_related(
            'items__service__category',
            'media',
            'transactions',
            'sc_status_updates',
        )
        .first()
    )
    if not order:
        return redirect('sc_all_orders')
 
    scanner = Scanner_db.objects.filter(current_order=order).first()
    if not scanner and order.scanner_label_used:
        scanner = Scanner_db.objects.filter(scanner_label=order.scanner_label_used).first()
 
    if request.method == 'POST':
        action = request.POST.get('action', '')
 
        # ── SC Status Update (new) ────────────────────────────────────────
        if action == 'sc_status_update':
            sc_status = request.POST.get('sc_status', '').strip()
            note      = request.POST.get('sc_note', '').strip()
 
            valid_statuses = dict(SCStatusUpdate_db.SC_STATUS_CHOICES).keys()
            if sc_status in valid_statuses:
                # Require a note if status is 'other'
                if sc_status == 'other' and not note:
                    messages.error(request, 'Please add a note when selecting "Other".')
                    return redirect('sc_order_detail', pk=pk)
 
                SCStatusUpdate_db.objects.create(
                    order      = order,
                    status     = sc_status,
                    note       = note or None,
                    updated_by = request.session.get('sc_name', 'Service Centre'),
                )
                messages.success(request, f'Status updated: {dict(SCStatusUpdate_db.SC_STATUS_CHOICES)[sc_status]}')
            else:
                messages.error(request, 'Invalid status selected.')
 
        # ── Reset scanner ─────────────────────────────────────────────────
        elif action == 'reset_scanner':
            linked_scanner = Scanner_db.objects.filter(current_order=order).first()
            if linked_scanner:
                label = linked_scanner.scanner_label
                linked_scanner.reset()
                OrderStatusLog_db.objects.create(
                    order          = order,
                    order_status   = order.order_status,
                    payment_status = order.payment_status,
                    note           = f"Scanner tag {label} reset — now available for reuse.",
                    updated_by     = request.session.get('sc_name', 'Service Centre'),
                )
 
        # ── Log call ─────────────────────────────────────────────────────
        elif action == 'log_call':
            call_status = request.POST.get('call_status', '').strip()
            if call_status in dict(CallLog_db.CALL_STATUS_CHOICES):
                CallLog_db.objects.create(
                    order       = order,
                    call_status = call_status,
                    called_by   = request.session.get('sc_name', 'Service Centre'),
                )
 
        return redirect('sc_order_detail', pk=pk)
 
    # ── Build order items ─────────────────────────────────────────────────
    order_items = list(order.items.select_related('service', 'service__category'))
    if not order_items:
        class _Item:
            def __init__(self, o):
                self.service     = o.service
                self.price       = o.total_amount
                self.quantity    = 1
                self.total_price = o.total_amount
                self.notes       = o.special_instructions
        order_items = [_Item(order)]
 
    total_paid_txn = order.transactions.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    last_txn       = order.transactions.order_by('transaction_no').last()
 
    # ── SC status updates (newest first) ─────────────────────────────────
    sc_status_updates = order.sc_status_updates.order_by('-created_at')
 
    # Latest SC status for display at top
    latest_sc_status = sc_status_updates.first()
 
    return render(request, 'servicecentre/sc_order_detail.html', {
        'sc':                  sc,
        'order':               order,
        'order_items':         order_items,
        'scanner':             scanner,
        'status_logs':         order.status_logs.order_by('-created_at'),
        'call_logs':           order.call_logs.order_by('-called_at'),
        'call_status_choices': CallLog_db.CALL_STATUS_CHOICES,
        'subtotal':            sum(i.total_price for i in order_items),
        'delivery_charge':     order.delivery_charge,
        'grand_total':         order.grand_total,
        'amount_paid':         order.amount_paid,
        'balance_due':         order.balance_due,
        'total_paid_txn':      total_paid_txn,
        'last_txn':            last_txn,
        'sc_status_updates':   sc_status_updates,
        'latest_sc_status':    latest_sc_status,
        'sc_status_choices':   SCStatusUpdate_db.SC_STATUS_CHOICES,
    })
# ─── Customers ────────────────────────────────────────────────────────────────

@sc_login_required
def sc_customers(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    stores = _sc_stores(sc)
    cps = _sc_collection_points(sc)
    customers = (
        Customer_db.objects
        .filter(
            Q(store__in=stores) |
            Q(orders__collection_point__in=cps)
        )
        .distinct()
        .annotate(order_count=Count('orders'))
        .order_by('-created_at')
    )
    return render(request, 'servicecentre/sc_customers.html', {'sc': sc, 'customers': customers})


@sc_login_required
def sc_customer_detail(request, customer_id):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    cps = _sc_collection_points(sc)

    customer = get_object_or_404(Customer_db, id=customer_id)

    # Verify this customer belongs to this SC
    if not (
        Customer_db.objects.filter(id=customer_id, store__in=stores).exists() or
        ServiceOrder_db.objects.filter(customer=customer, collection_point__in=cps).exists()
    ):
        return redirect('sc_customers')

    orders = ServiceOrder_db.objects.filter(
        customer=customer
    ).filter(
        Q(store__in=stores) | Q(collection_point__in=cps)
    ).select_related('service', 'service__category').prefetch_related('items__service').order_by('-created_at')

    stats = orders.aggregate(
        total_spent  = Sum('total_amount'),
        total_orders = Count('id'),
    )
    total_spent  = stats['total_spent']  or Decimal('0')
    total_orders = stats['total_orders'] or 0
    delivered    = orders.filter(order_status='Delivered').count()
    pending      = orders.filter(order_status='Pending').count()

    paginator   = Paginator(orders, 20)
    orders      = paginator.get_page(request.GET.get('page'))

    return render(request, 'servicecentre/sc_customer_detail.html', {
        'sc':            sc,
        'customer':      customer,
        'orders':        orders,
        'total_spent':   total_spent,
        'total_orders':  total_orders,
        'completed':     delivered,
        'pending_orders': pending,
    })

# ─── Reviews ──────────────────────────────────────────────────────────────────

@sc_login_required
def sc_reviews(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    return render(request, 'servicecentre/sc_reviews.html', {'sc': sc, 'reviews': []})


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
    if date_from: orders = orders.filter(created_at__date__gte=date_from)
    if date_to:   orders = orders.filter(created_at__date__lte=date_to)
    if status:    orders = orders.filter(order_status=status)
    orders = orders.order_by('-created_at')
    context = {
        'sc': sc, 'orders': orders,
        'total_revenue': orders.aggregate(s=Sum('total_amount'))['s'] or 0,
        'total_count':   orders.count(),
        'delivered':     orders.filter(order_status='Delivered').count(),
        'pending':       orders.filter(order_status='Pending').count(),
        'cancelled':     orders.filter(order_status='Cancelled').count(),
        'date_from': date_from, 'date_to': date_to, 'status': status,
    }
    return render(request, 'servicecentre/sc_order_report.html', context)


@sc_login_required
def sc_customer_report(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    stores = _sc_stores(sc)
    cps = _sc_collection_points(sc)

    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()

    customers = (
        Customer_db.objects
        .filter(
            Q(store__in=stores) |
            Q(orders__collection_point__in=cps)
        )
        .distinct()
        .annotate(
            order_count  = Count('orders', distinct=True),
            total_spent  = Sum('orders__total_amount')
        )
        .order_by('-total_spent')
    )

    if date_from: customers = customers.filter(created_at__date__gte=date_from)
    if date_to:   customers = customers.filter(created_at__date__lte=date_to)

    context = {
        'sc':               sc,
        'customers':        customers,
        'total_customers':  customers.count(),
        'total_revenue':    customers.aggregate(s=Sum('total_spent'))['s'] or 0,
        'repeat_customers': customers.filter(order_count__gt=1).count(),
        'date_from':        date_from,
        'date_to':          date_to,
    }
    return render(request, 'servicecentre/sc_customer_report.html', context)


@sc_login_required
def sc_product_report(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')
    stores = _sc_stores(sc)
    items = (
        ServiceOrder_db.objects
        .filter(store__in=stores)
        .values('product_type', 'service__service_name', 'service__category__category_name')
        .annotate(total_qty=Count('id'), total_revenue=Sum('total_amount'))
        .order_by('-total_revenue')
    )
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to', '').strip()
    if date_from: items = items.filter(created_at__date__gte=date_from)
    if date_to:   items = items.filter(created_at__date__lte=date_to)
    context = {
        'sc': sc, 'items': items,
        'grand_total': items.aggregate(s=Sum('total_revenue'))['s'] or 0,
        'grand_qty':   items.aggregate(q=Sum('total_qty'))['q'] or 0,
        'date_from': date_from, 'date_to': date_to,
    }
    return render(request, 'servicecentre/sc_product_report.html', context)


# ─── Profile ──────────────────────────────────────────────────────────────────

@sc_login_required
def sc_profile(request):
    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    if request.method == 'POST':
        action = request.POST.get('action', 'profile')

        if action == 'profile':
            sc.service_centre_name = request.POST.get('service_centre_name', sc.service_centre_name).strip()
            sc.operator_full_name  = request.POST.get('operator_full_name',  sc.operator_full_name).strip()
            sc.operator_phone      = request.POST.get('operator_phone',      sc.operator_phone).strip()
            sc.operator_email      = request.POST.get('operator_email',      sc.operator_email).strip()
            sc.location            = request.POST.get('location',            sc.location).strip()
            sc.pincode             = request.POST.get('pincode',             sc.pincode or '').strip() or None
            sc.address             = request.POST.get('address',             sc.address or '').strip()
            sc.save()
            request.session['sc_name'] = sc.service_centre_name or sc.service_centre_code
            messages.success(request, 'Profile updated successfully.')

        elif action == 'password':
            current = request.POST.get('current_password', '').strip()
            new_pw  = request.POST.get('new_password', '').strip()
            confirm = request.POST.get('confirm_password', '').strip()

            if sc.password != current:
                messages.error(request, 'Current password is incorrect.')
            elif new_pw != confirm:
                messages.error(request, 'New passwords do not match.')
            elif len(new_pw) < 6:
                messages.error(request, 'Password must be at least 6 characters.')
            else:
                sc.password = new_pw
                sc.save()
                messages.success(request, 'Password changed successfully.')

        return redirect('sc_profile')

    return render(request, 'servicecentre/sc_profile.html', {'sc': sc})

# ─────────────────────────────────────────────────────────────────────────────
# Add these views to your service centre views file (e.g. sc_views.py)
# ─────────────────────────────────────────────────────────────────────────────

from django.core.paginator import Paginator
from django.db.models import Avg, Q
from django.shortcuts import get_object_or_404, render

from app.models import ServiceCentre_db, ServiceOrder_db, ServiceOrderReview_db, Store_db


# ─────────────────────────────────────────────
# LIST  — /sc/reviews/
# ─────────────────────────────────────────────
@sc_login_required   # replace with your actual SC login decorator
def sc_reviews(request):
    sc_id = request.session.get('sc_id')   # adjust to your session key
    sc    = ServiceCentre_db.objects.get(id=sc_id)

    tab           = request.GET.get('tab', 'active')
    search        = request.GET.get('search', '').strip()
    rating_filter = request.GET.get('rating', '').strip()
    store_filter  = request.GET.get('store', '').strip()

    # All stores under this service centre
    stores = Store_db.objects.filter(service_centre=sc)

    # Base: reviews for all orders in all stores under this SC
    base_qs = ServiceOrderReview_db.objects.filter(
        order__store__service_centre=sc
    ).select_related('customer', 'order', 'order__store', 'order_item__service',
                     'order_item__service__category')

    # ── Tab filter ────────────────────────────────────────────────────────
    if tab == 'hidden':
        qs = base_qs.filter(status='hidden')
    elif tab == 'pending':
        qs = base_qs.filter(status='pending')
    else:
        tab = 'active'
        qs  = base_qs.filter(status='active')

    # ── Store filter ──────────────────────────────────────────────────────
    if store_filter and store_filter.isdigit():
        qs = qs.filter(order__store_id=int(store_filter))

    # ── Search ────────────────────────────────────────────────────────────
    if search:
        qs = qs.filter(
            Q(customer__customer_name__icontains=search) |
            Q(order__order_id__icontains=search)         |
            Q(order__product_type__icontains=search)     |
            Q(order__store__store_name__icontains=search)|
            Q(review_text__icontains=search)
        )

    # ── Rating filter ─────────────────────────────────────────────────────
    if rating_filter == '3below':
        qs = qs.filter(rating__lte=3)
    elif rating_filter and rating_filter.isdigit():
        qs = qs.filter(rating=int(rating_filter))

    qs = qs.order_by('-created_at')

    # ── KPI stats (from ALL sc reviews, not filtered) ─────────────────────
    total_reviews   = base_qs.count()
    avg_rating      = base_qs.aggregate(a=Avg('rating'))['a'] or 0
    avg_rating      = round(avg_rating, 1)
    five_star       = base_qs.filter(rating=5).count()
    hidden_count    = base_qs.filter(status='hidden').count()
    pending_count   = base_qs.filter(status='pending').count()
    published_count = base_qs.filter(status='active').count()

    # ── Star counts ───────────────────────────────────────────────────────
    star5 = base_qs.filter(rating=5).count()
    star4 = base_qs.filter(rating=4).count()
    star3 = base_qs.filter(rating=3).count()
    star2 = base_qs.filter(rating=2).count()
    star1 = base_qs.filter(rating=1).count()

    # ── Pagination ────────────────────────────────────────────────────────
    paginator = Paginator(qs, 15)
    page_obj  = paginator.get_page(request.GET.get('page'))

    return render(request, 'servicecentre/sc_reviews.html', {
        'reviews':         page_obj,
        'page_obj':        page_obj,
        'tab':             tab,
        'search':          search,
        'rating_filter':   rating_filter,
        'store_filter':    store_filter,
        'stores':          stores,
        # KPIs
        'total_reviews':   total_reviews,
        'avg_rating':      avg_rating,
        'five_star':       five_star,
        'hidden_count':    hidden_count,
        'pending_count':   pending_count,
        'published_count': published_count,
        # Star counts
        'star5': star5, 'star4': star4, 'star3': star3,
        'star2': star2, 'star1': star1,
    })


# ─────────────────────────────────────────────
# DETAIL  — /sc/reviews/<id>/
# ─────────────────────────────────────────────
@sc_login_required
def sc_review_detail(request, review_id):
    sc_id = request.session.get('sc_id')
    sc    = ServiceCentre_db.objects.get(id=sc_id)

    review = get_object_or_404(
        ServiceOrderReview_db.objects.select_related(
            'customer', 'order', 'order__store',
            'order_item__service', 'order_item__service__category'
        ),
        id=review_id,
        order__store__service_centre=sc   # security: only reviews for this SC
    )

    other_reviews = ServiceOrderReview_db.objects.filter(
        customer=review.customer,
        order__store__service_centre=sc,
    ).exclude(id=review.id).select_related(
        'order', 'order__store', 'order_item__service'
    ).order_by('-created_at')

    all_orders = ServiceOrder_db.objects.filter(
        customer=review.customer,
        store__service_centre=sc,
    ).order_by('-created_at')

    return render(request, 'servicecentre/sc_review_detail.html', {
        'review':        review,
        'other_reviews': other_reviews,
        'all_orders':    all_orders,
    })

@sc_login_required
def sc_service_report(request):
    from app.models import ServiceOrderItem_db
    from django.db.models import Sum, Count, Avg, Q
    from decimal import Decimal

    sc = get_sc(request)
    if not sc:
        return redirect('sc_login')

    stores = _sc_stores(sc)
    cps    = _sc_collection_points(sc)

    # ── GET params ────────────────────────────────────────────────────────
    search    = request.GET.get('search',    '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to   = request.GET.get('date_to',   '').strip()

    # ── Base queryset: items for all stores + CPs under this SC ──────────
    items_qs = ServiceOrderItem_db.objects.filter(
        Q(order__store__in=stores) |
        Q(order__collection_point__in=cps),
        service__isnull=False,
    ).distinct()

    # ── Filters ───────────────────────────────────────────────────────────
    if date_from:
        items_qs = items_qs.filter(order__created_at__date__gte=date_from)
    if date_to:
        items_qs = items_qs.filter(order__created_at__date__lte=date_to)
    if search:
        items_qs = items_qs.filter(
            Q(service__service_name__icontains=search) |
            Q(service__category__category_name__icontains=search)
        )

    # ── Aggregate by service ──────────────────────────────────────────────
    items = list(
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
        .order_by('-total_revenue')
    )

    # ── KPIs ──────────────────────────────────────────────────────────────
    total_revenue  = sum(i['total_revenue'] or Decimal('0') for i in items)
    total_orders   = sum(i['total_orders']                  for i in items)
    total_services = len(items)

    return render(request, 'servicecentre/sc_service_report.html', {
        'sc':             sc,
        'items':          items,
        'total_revenue':  total_revenue,
        'total_orders':   total_orders,
        'total_services': total_services,
        'date_from':      date_from,
        'date_to':        date_to,
        'search':         search,
    })