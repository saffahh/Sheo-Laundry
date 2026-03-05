from django.contrib import admin

from .models import (
    Managers_db,
    ServiceCentre_db,
    Service_db,
    Store_db,
    Category_db,
    Customer_db,
    ServiceOrder_db,
    Scanner_db,
    CollectionPoint_db,
    ServiceOrderReview_db

)

admin.site.register(Managers_db)
admin.site.register(Service_db)
admin.site.register(ServiceCentre_db)
admin.site.register(Store_db)
admin.site.register(Category_db)
admin.site.register(Customer_db)
admin.site.register(ServiceOrder_db)
admin.site.register(Scanner_db)
admin.site.register(CollectionPoint_db)
admin.site.register(ServiceOrderReview_db)


# Register your models here.

