from django.contrib import admin

from .models import Finding, Garage, InsulationSchedule, Plan, Project, Room, Stair
from .rules import run_all_checks


class RoomInline(admin.TabularInline):
    model = Room
    extra = 0


class StairInline(admin.TabularInline):
    model = Stair
    extra = 0


class GarageInline(admin.StackedInline):
    model = Garage
    extra = 0
    max_num = 1


class InsulationScheduleInline(admin.StackedInline):
    model = InsulationSchedule
    extra = 0
    max_num = 1


class FindingInline(admin.TabularInline):
    model = Finding
    extra = 0
    fields = ('category', 'severity', 'message', 'code_reference', 'room', 'stair')
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ('name', 'address', 'owner', 'updated_at')
    list_filter = ('owner',)
    search_fields = ('name', 'address')


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'jurisdiction', 'created_at', 'finding_count')
    list_filter = ('jurisdiction',)
    inlines = [RoomInline, StairInline, GarageInline, InsulationScheduleInline, FindingInline]
    actions = ['run_rule_checks']

    @admin.display(description='Findings')
    def finding_count(self, obj):
        return obj.findings.count()

    @admin.action(description='Run Stage 1 rule checks')
    def run_rule_checks(self, request, queryset):
        total = 0
        for plan in queryset:
            total += len(run_all_checks(plan))
        self.message_user(request, f'Generated {total} finding(s) across {queryset.count()} plan(s).')


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ('name', 'plan', 'room_type', 'ceiling_height_in')
    list_filter = ('room_type',)


@admin.register(Stair)
class StairAdmin(admin.ModelAdmin):
    list_display = ('label', 'plan', 'width_in', 'tread_depth_in', 'riser_height_in', 'headroom_in')


@admin.register(Finding)
class FindingAdmin(admin.ModelAdmin):
    list_display = ('plan', 'category', 'severity', 'message', 'created_at')
    list_filter = ('category', 'severity')
    search_fields = ('message',)
