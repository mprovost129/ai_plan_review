from django import forms

from .models import Garage, InsulationSchedule, Plan, Project, Room, Stair


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = ['name', 'address']


class PlanForm(forms.ModelForm):
    class Meta:
        model = Plan
        fields = ['label', 'jurisdiction', 'drawing_file']


class RoomForm(forms.ModelForm):
    class Meta:
        model = Room
        fields = [
            'name',
            'room_type',
            'ceiling_height_in',
            'door_width_in',
            'door_height_in',
            'door_role',
            'ventilation',
            'has_gfci',
            'has_smoke_detector',
            'smoke_detector_type',
            'has_co_alarm',
            'egress_window_width_in',
            'egress_window_height_in',
            'egress_window_sill_height_in',
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The model field is nullable so hands-free bulk room creation (which
        # can't know ceiling height from a 2D floor plan) can leave it blank —
        # but a human filling in the checklist by hand should still be
        # required to enter it.
        self.fields['ceiling_height_in'].required = True


class StairForm(forms.ModelForm):
    class Meta:
        model = Stair
        fields = [
            'label',
            'width_in',
            'tread_depth_in',
            'riser_height_in',
            'riser_count',
            'headroom_in',
            'has_handrail',
            'handrail_height_in',
            'has_guardrail',
            'guardrail_height_in',
        ]


class GarageForm(forms.ModelForm):
    class Meta:
        model = Garage
        fields = ['is_attached', 'separation_wall_fire_rated', 'door_fire_rated', 'door_self_closing']


class InsulationScheduleForm(forms.ModelForm):
    class Meta:
        model = InsulationSchedule
        fields = ['climate_zone', 'wall_rvalue', 'ceiling_rvalue', 'floor_rvalue']
