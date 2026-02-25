from django.db import models
from django.utils.text import slugify
from django.utils import timezone


class Managers_db(models.Model):
    manager_id = models.CharField(max_length=150)
    username = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=255)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=15)
    email = models.EmailField(unique=True)

   
    address = models.TextField(blank=True, null=True)
    date_of_birth = models.DateField(blank=True, null=True)

    status = models.CharField(
        max_length=10,
        choices=[('active', 'Active'), ('inactive', 'Inactive')],
        default='active'
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    permissions = models.TextField(blank=True, null=True)

    def __str__(self):
        return self.full_name


class ServiceCentre_db(models.Model):
    service_centre_code = models.CharField(max_length=150, unique=True)
    username = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=255)
    operator_full_name = models.CharField(max_length=150)
    operator_phone = models.CharField(max_length=15)
    operator_email = models.EmailField(unique=True)
    service_centre_name = models.CharField(max_length=150, blank=True, null=True)
    location = models.CharField(max_length=150)
    address = models.TextField(blank=True, null=True)
    status = models.CharField(
        max_length=10,
        choices=[('active', 'Active'), ('inactive', 'Inactive')],
        default='active'
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.service_centre_name or self.service_centre_code



class Category_db(models.Model):
    category_name = models.CharField(max_length=255)
    category_code = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True, blank=True)  
    created_on = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=50, default='active')

    def __str__(self):
        return self.category_name

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.category_name)
            slug = base_slug
            counter = 1
            while Category_db.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)



class Service_db(models.Model):

    SERVICE_NAME_CHOICES = [
        ('cleaning', 'Cleaning'),
        ('repairing', 'Repairing'),
        ('polishing', 'Polishing'),
        ('restoration', 'Restoration'),
    ]

    service_name = models.CharField(
        max_length=50,
        choices=SERVICE_NAME_CHOICES
    )

    service_description = models.TextField()

    category = models.ForeignKey(
        'Category_db',
        on_delete=models.CASCADE,
        related_name='services'
    )

    service_price = models.DecimalField(max_digits=10, decimal_places=2)
    estimated_time = models.CharField(max_length=50)

    status = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.get_service_name_display()} - {self.category.category_name}"

class Store_db(models.Model):
    service_centre = models.ForeignKey(ServiceCentre_db, on_delete=models.SET_NULL, null=True)
    store_code = models.CharField(max_length=150)
    username = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=255)
    owner_full_name = models.CharField(max_length=150)
    owner_phone = models.CharField(max_length=15)
    owner_email = models.EmailField(unique=True)
    store_name = models.TextField(blank=True, null=True) 
    location = models.CharField(max_length=150)
    address = models.TextField(blank=True, null=True) 
    status = models.CharField(max_length=10, choices=[('active','Active'), ('inactive','Inactive')], default='active')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.store_name

class CollectionPoint_db(models.Model):

    COLLECTION_POINT_TYPE_CHOICES = [
        ('store', 'Store'),
        ('independent', 'Independent'),
    ]

    collection_point_code = models.CharField(max_length=150, unique=True)
    username = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=255)

    # Linked to store (optional — independent points won't have one)
    store = models.ForeignKey(
        'Store_db',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='collection_points'
    )

    # Also optionally linked to a service centre directly
    service_centre = models.ForeignKey(
        'ServiceCentre_db',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='collection_points'
    )

    point_type = models.CharField(
        max_length=20,
        choices=COLLECTION_POINT_TYPE_CHOICES,
        default='store'
    )

    operator_full_name = models.CharField(max_length=150)
    operator_phone = models.CharField(max_length=15)
    operator_email = models.EmailField(unique=True)

    collection_point_name = models.CharField(max_length=150)
    location = models.CharField(max_length=150)
    address = models.TextField(blank=True, null=True)

    status = models.CharField(
        max_length=10,
        choices=[('active', 'Active'), ('inactive', 'Inactive')],
        default='active'
    )
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.collection_point_name} ({self.get_point_type_display()})"


# ─────────────────────────────────────────────
# CUSTOMER
# ─────────────────────────────────────────────
class Customer_db(models.Model):
    store = models.ForeignKey(Store_db, on_delete=models.CASCADE, related_name='customers')
    customer_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=15)
    email = models.EmailField(blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.customer_name} ({self.phone})"


# ─────────────────────────────────────────────
# SERVICE ORDER
# ─────────────────────────────────────────────
class ServiceOrder_db(models.Model):

    DELIVERY_TYPE_CHOICES = [
    ('store', 'Store Pickup'),
    ('home',  'Home Delivery'),
    ]

    STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Processing', 'Processing'),
        ('Ready', 'Ready'),
        ('Delivered', 'Delivered'),
        ('Cancelled', 'Cancelled'),
    ]

    ORDER_TYPE_CHOICES = [
        ('store', 'Store'),
        ('kiosk', 'Kiosk'),
    ]

    # Auto-generated order ID
    order_id = models.CharField(max_length=50, unique=True, blank=True)

    # Relations
    store = models.ForeignKey(Store_db, on_delete=models.CASCADE, related_name='orders')
    customer = models.ForeignKey(Customer_db, on_delete=models.CASCADE, related_name='orders')

    # Product details
    product_type = models.CharField(max_length=150)   # e.g. Sneakers, Boots, Sandals
    product_brand = models.CharField(max_length=150, blank=True, null=True)
    product_model = models.CharField(max_length=150, blank=True, null=True)
    product_color = models.CharField(max_length=100, blank=True, null=True)
    product_condition = models.TextField(blank=True, null=True)  # notes on condition

    # Service
    service = models.ForeignKey(Service_db, on_delete=models.SET_NULL, null=True, related_name='orders')
    special_instructions = models.TextField(blank=True, null=True)

    # Pricing
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)

    # Dates
    pickup_date = models.DateField(blank=True, null=True)
    delivery_date = models.DateField(blank=True, null=True)

    # Status
    order_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Pending')
    order_type = models.CharField(max_length=10, choices=ORDER_TYPE_CHOICES, default='store')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    delivery_type    = models.CharField(max_length=10, choices=DELIVERY_TYPE_CHOICES, default='store')
    delivery_city    = models.CharField(max_length=150, blank=True, null=True)
    delivery_address = models.TextField(blank=True, null=True)
    delivery_charge  = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)


    def save(self, *args, **kwargs):
        if not self.order_id:
            last = ServiceOrder_db.objects.order_by('-id').first()
            num = (last.id + 1) if last else 1
            self.order_id = f"ORD{str(num).zfill(5)}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.order_id} - {self.customer.customer_name}"

class ServiceOrderItem_db(models.Model):
    order = models.ForeignKey(
        'ServiceOrder_db',
        on_delete=models.CASCADE,
        related_name='items'
    )
    service = models.ForeignKey(
        'Service_db',
        on_delete=models.SET_NULL,
        null=True,
        related_name='order_items'
    )
    price = models.DecimalField(max_digits=10, decimal_places=2)  # snapshot at time of order

    def __str__(self):
        return f"{self.order.order_id} – {self.service}"


# Create your models here.
