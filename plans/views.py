import anthropic
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    UpdateView,
)

from .drawing_extraction import extract_drawing_text
from .forms import (
    GarageForm,
    InsulationScheduleForm,
    PlanForm,
    ProjectForm,
    RoomForm,
    StairForm,
)
from .geometry_matching import match_alarms_to_room, match_openings_to_room
from .geometry_recognition import (
    GUESSED_DOOR_ROLE_DISPLAY,
    guess_door_role,
    guess_room_type,
    recognize_all_floor_plan_pages,
    recognize_rooms,
)
from .models import Garage, InsulationSchedule, Plan, Project, Room, Stair
from .opening_parsing import parse_opening_size
from .plan_visualization import render_annotated_page
from .rules import run_all_checks


class ProjectListView(LoginRequiredMixin, ListView):
    model = Project

    def get_queryset(self):
        return Project.objects.filter(owner=self.request.user)


class ProjectCreateView(LoginRequiredMixin, CreateView):
    model = Project
    form_class = ProjectForm

    def form_valid(self, form):
        form.instance.owner = self.request.user
        return super().form_valid(form)


class ProjectDetailView(LoginRequiredMixin, DetailView):
    model = Project

    def get_queryset(self):
        return Project.objects.filter(owner=self.request.user)


class ProjectUpdateView(LoginRequiredMixin, UpdateView):
    model = Project
    form_class = ProjectForm

    def get_queryset(self):
        return Project.objects.filter(owner=self.request.user)


class ProjectDeleteView(LoginRequiredMixin, DeleteView):
    model = Project
    success_url = reverse_lazy('plans:project-list')

    def get_queryset(self):
        return Project.objects.filter(owner=self.request.user)


class PlanCreateView(LoginRequiredMixin, CreateView):
    model = Plan
    form_class = PlanForm

    def dispatch(self, request, *args, **kwargs):
        self.project = get_object_or_404(Project, pk=kwargs['project_pk'], owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.project = self.project
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        return super().get_context_data(project=self.project, **kwargs)


class PlanDetailView(LoginRequiredMixin, DetailView):
    model = Plan

    def get_queryset(self):
        return Plan.objects.filter(project__owner=self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['garage'] = getattr(self.object, 'garage', None)
        ctx['insulation_schedule'] = getattr(self.object, 'insulation_schedule', None)
        recognized_rooms = []
        for room in self.object.recognized_rooms:
            door, window = match_openings_to_room(room, self.object.recognized_openings)
            alarms = match_alarms_to_room(room, self.object.recognized_alarms)
            alarm_types = {a.get('alarm_type') for a in alarms}
            door_size = parse_opening_size(door['label']) if door else None
            window_size = parse_opening_size(window['label']) if window else None
            door_role = guess_door_role(door.get('guessed_role')) if door else ''
            has_smoke = bool(alarm_types & {'smoke', 'combo'})
            has_co = bool(alarm_types & {'co', 'combo'})
            recognized_rooms.append({
                **room,
                'guessed_room_type': guess_room_type(room['label']),
                'matched_door_width_in': door_size[0] if door_size else None,
                'matched_door_height_in': door_size[1] if door_size else None,
                'matched_window_width_in': window_size[0] if window_size else None,
                'matched_window_height_in': window_size[1] if window_size else None,
                'matched_door_role': door_role,
                'matched_door_role_display': dict(Room.DoorRole.choices).get(door_role, ''),
                'matched_has_smoke_detector': has_smoke,
                'matched_has_co_alarm': has_co,
            })
        ctx['recognized_rooms'] = recognized_rooms
        ctx['recognized_openings'] = [
            {
                **opening,
                'parsed_size': (
                    f'{size[0]}"×{size[1]}"'
                    if (size := parse_opening_size(opening.get('label')))
                    else ''
                ),
                'guessed_role_display': GUESSED_DOOR_ROLE_DISPLAY.get(opening.get('guessed_role'), ''),
            }
            for opening in self.object.recognized_openings
        ]
        ctx['recognized_alarms'] = self.object.recognized_alarms
        ctx['recognized_pages'] = sorted(
            {r['page'] for r in self.object.recognized_rooms}
            | {o['page'] for o in self.object.recognized_openings}
            | {a['page'] for a in self.object.recognized_alarms}
        )
        return ctx


class PlanUpdateView(LoginRequiredMixin, UpdateView):
    model = Plan
    form_class = PlanForm

    def get_queryset(self):
        return Plan.objects.filter(project__owner=self.request.user)


class PlanDeleteView(LoginRequiredMixin, DeleteView):
    model = Plan

    def get_queryset(self):
        return Plan.objects.filter(project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:project-detail', kwargs={'pk': self.object.project_id})


class RunChecksView(LoginRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        run_all_checks(plan)
        return redirect('plans:plan-detail', pk=plan.pk)


class ExtractDrawingTextView(LoginRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        if plan.drawing_file:
            extract_drawing_text(plan)
        else:
            messages.error(request, 'Upload a drawing PDF before extracting text.')
        return redirect('plans:plan-detail', pk=plan.pk)


class RecognizeRoomsView(LoginRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        if not plan.drawing_file:
            messages.error(request, 'Upload a drawing PDF before recognizing rooms.')
            return redirect('plans:plan-detail', pk=plan.pk)
        try:
            page_number = int(request.POST.get('page_number') or 1)
        except ValueError:
            page_number = 1
        try:
            recognize_rooms(plan, page_number=page_number)
        except (anthropic.APIError, ValueError) as exc:
            messages.error(request, f'Room recognition failed: {exc}')
        return redirect('plans:plan-detail', pk=plan.pk)


class AutoRecognizeRoomsView(LoginRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        if not plan.drawing_file:
            messages.error(request, 'Upload a drawing PDF before recognizing rooms.')
            return redirect('plans:plan-detail', pk=plan.pk)
        try:
            results = recognize_all_floor_plan_pages(plan)
        except (anthropic.APIError, ValueError) as exc:
            messages.error(request, f'Auto-detect failed: {exc}')
        else:
            total_rooms = sum(len(rooms) for rooms in results.values())
            pages = ', '.join(str(p) for p in sorted(results))
            messages.success(
                request,
                f'Recognized {total_rooms} room(s) across {len(results)} '
                f'floor plan page(s): {pages}.',
            )
        return redirect('plans:plan-detail', pk=plan.pk)


class AddAllRecognizedRoomsView(LoginRequiredMixin, View):
    """Bulk-create a checklist Room for every recognized room not already
    matched (by case-insensitive name) to an existing one, pre-filling door/
    egress-window dimensions when a recognized opening overlaps that room
    and its label parses as a standard size tag, the matched door's
    AI-guessed egress role (see `geometry_recognition.guess_door_role`), and
    smoke/CO alarm presence from any recognized alarm symbol inside the room
    (see `geometry_matching.match_alarms_to_room`). Massachusetts requires a
    tagged primary AND secondary egress door, and every bedroom needs a
    smoke alarm — guessing these from what's already drawn (front door =
    primary, by default; an alarm symbol in the room = present) saves the
    designer from tagging every door and alarm by hand. These are guesses,
    not determinations: wrong on a given plan, each is a one-field edit away
    on the room's "Edit" page — no different from correcting a mislabeled
    room name. Detector *type* (photoelectric vs. ionization) is never
    guessed — that's not shown on a floor plan symbol."""

    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        existing_names = {r.name.strip().lower() for r in plan.rooms.all()}
        created = 0
        for recognized in plan.recognized_rooms:
            label = recognized['label'].strip()
            if not label or label.lower() in existing_names:
                continue
            room_type = guess_room_type(label)
            door, window = match_openings_to_room(recognized, plan.recognized_openings)
            alarms = match_alarms_to_room(recognized, plan.recognized_alarms)
            alarm_types = {a.get('alarm_type') for a in alarms}
            fields = {}
            door_size = parse_opening_size(door['label']) if door else None
            if door_size:
                fields['door_width_in'], fields['door_height_in'] = door_size
            if door:
                door_role = guess_door_role(door.get('guessed_role'))
                if door_role:
                    fields['door_role'] = door_role
            if alarm_types & {'smoke', 'combo'}:
                fields['has_smoke_detector'] = True
            if alarm_types & {'co', 'combo'}:
                fields['has_co_alarm'] = True
            if room_type == Room.RoomType.BEDROOM:
                window_size = parse_opening_size(window['label']) if window else None
                if window_size:
                    fields['egress_window_width_in'], fields['egress_window_height_in'] = window_size
            Room.objects.create(plan=plan, name=label, room_type=room_type, **fields)
            existing_names.add(label.lower())
            created += 1

        if created:
            messages.success(
                request,
                f'Added {created} room(s) from recognized data. Ceiling height, alarm type '
                f'(photoelectric/ionization), and any guessed door role (primary/secondary '
                f'egress) still need a quick review — a floor plan alone can\'t confirm any '
                f'of those.',
            )
        else:
            messages.info(
                request, 'No new rooms to add — recognized rooms already match existing checklist entries.'
            )
        return redirect('plans:plan-detail', pk=plan.pk)


class PlanAnnotatedImageView(LoginRequiredMixin, View):
    def get(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk, project__owner=request.user)
        try:
            page_number = int(request.GET.get('page', 1))
        except ValueError:
            return HttpResponseBadRequest('page must be an integer')
        try:
            png_bytes = render_annotated_page(plan, page_number)
        except ValueError as exc:
            return HttpResponseBadRequest(str(exc))
        return HttpResponse(png_bytes, content_type='image/png')


class RoomCreateView(LoginRequiredMixin, CreateView):
    model = Room
    form_class = RoomForm

    def dispatch(self, request, *args, **kwargs):
        self.plan = get_object_or_404(Plan, pk=kwargs['plan_pk'], project__owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        initial = super().get_initial()
        if 'label' in self.request.GET:
            initial['name'] = self.request.GET['label']
        room_type = self.request.GET.get('room_type')
        if room_type in Room.RoomType.values:
            initial['room_type'] = room_type
        door_role = self.request.GET.get('door_role')
        if door_role in Room.DoorRole.values:
            initial['door_role'] = door_role
        for field in (
            'door_width_in', 'door_height_in',
            'egress_window_width_in', 'egress_window_height_in',
        ):
            value = self.request.GET.get(field)
            if value and value.isdigit():
                initial[field] = int(value)
        for field in ('has_smoke_detector', 'has_co_alarm'):
            if self.request.GET.get(field) == '1':
                initial[field] = True
        return initial

    def form_valid(self, form):
        form.instance.plan = self.plan
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.plan.pk})

    def get_context_data(self, **kwargs):
        return super().get_context_data(plan=self.plan, **kwargs)


class RoomUpdateView(LoginRequiredMixin, UpdateView):
    model = Room
    form_class = RoomForm

    def get_queryset(self):
        return Room.objects.filter(plan__project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.object.plan_id})


class RoomDeleteView(LoginRequiredMixin, DeleteView):
    model = Room

    def get_queryset(self):
        return Room.objects.filter(plan__project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.object.plan_id})


class StairCreateView(LoginRequiredMixin, CreateView):
    model = Stair
    form_class = StairForm

    def dispatch(self, request, *args, **kwargs):
        self.plan = get_object_or_404(Plan, pk=kwargs['plan_pk'], project__owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.plan = self.plan
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.plan.pk})

    def get_context_data(self, **kwargs):
        return super().get_context_data(plan=self.plan, **kwargs)


class StairUpdateView(LoginRequiredMixin, UpdateView):
    model = Stair
    form_class = StairForm

    def get_queryset(self):
        return Stair.objects.filter(plan__project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.object.plan_id})


class StairDeleteView(LoginRequiredMixin, DeleteView):
    model = Stair

    def get_queryset(self):
        return Stair.objects.filter(plan__project__owner=self.request.user)

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.object.plan_id})


class GarageUpdateView(LoginRequiredMixin, UpdateView):
    model = Garage
    form_class = GarageForm

    def dispatch(self, request, *args, **kwargs):
        self.plan = get_object_or_404(Plan, pk=kwargs['plan_pk'], project__owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        obj, _ = Garage.objects.get_or_create(plan=self.plan)
        return obj

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.plan.pk})


class InsulationScheduleUpdateView(LoginRequiredMixin, UpdateView):
    model = InsulationSchedule
    form_class = InsulationScheduleForm

    def dispatch(self, request, *args, **kwargs):
        self.plan = get_object_or_404(Plan, pk=kwargs['plan_pk'], project__owner=request.user)
        return super().dispatch(request, *args, **kwargs)

    def get_object(self, queryset=None):
        obj, _ = InsulationSchedule.objects.get_or_create(plan=self.plan)
        return obj

    def get_success_url(self):
        return reverse('plans:plan-detail', kwargs={'pk': self.plan.pk})
