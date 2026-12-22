import 'package:flutter/material.dart';
import 'package:memora/base/form_widgets.dart';
import 'package:memora/models/reminder.dart';
import 'package:memora/services/notification_service.dart';
import 'package:memora/services/reminder_store.dart';
import 'package:memora/theme.dart';

const _weekdays = [
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
  'Sunday',
];

/// "Today at 9:00 AM", "Tomorrow at 2:30 PM", "Friday at 5:00 PM",
/// "Every day at 9:00 AM", "Every Monday at 10:00 AM", ...
String describeReminderTime(BuildContext context, Reminder r,
    {DateTime? at}) {
  final loc = MaterialLocalizations.of(context);
  final when = at ?? r.nextOccurrence() ?? r.dateTime;
  final time = loc.formatTimeOfDay(TimeOfDay.fromDateTime(when));

  switch (r.repeat) {
    case ReminderRepeat.daily:
      return 'Every day at $time';
    case ReminderRepeat.weekly:
      return 'Every ${_weekdays[r.dateTime.weekday - 1]} at $time';
    case ReminderRepeat.once:
      return '${describeDay(context, when)} at $time';
  }
}

String describeDay(BuildContext context, DateTime day) {
  final now = DateTime.now();
  final today = DateTime(now.year, now.month, now.day);
  final target = DateTime(day.year, day.month, day.day);
  final diff = target.difference(today).inDays;

  if (diff == 0) return 'Today';
  if (diff == 1) return 'Tomorrow';
  if (diff == -1) return 'Yesterday';
  if (diff > 1 && diff < 7) return _weekdays[day.weekday - 1];
  return MaterialLocalizations.of(context).formatMediumDate(day);
}

/// Full-screen form to create a reminder, or edit [reminder] if given.
class ReminderEditorScreen extends StatefulWidget {
  const ReminderEditorScreen({super.key, this.reminder});

  final Reminder? reminder;

  @override
  State<ReminderEditorScreen> createState() => _ReminderEditorScreenState();
}

class _ReminderEditorScreenState extends State<ReminderEditorScreen> {
  late final TextEditingController _title;
  late final TextEditingController _note;
  late DateTime _date;
  late TimeOfDay _time;
  late ReminderRepeat _repeat;
  late ReminderCategory _category;

  bool _saving = false;
  String? _error;

  bool get _isEditing => widget.reminder != null;

  @override
  void initState() {
    super.initState();
    final r = widget.reminder;
    // New reminders default to the next full hour.
    final start = r?.dateTime ??
        DateTime.now()
            .add(const Duration(hours: 1))
            .copyWith(minute: 0, second: 0, millisecond: 0, microsecond: 0);

    _title = TextEditingController(text: r?.title ?? '');
    _note = TextEditingController(text: r?.note ?? '');
    _date = DateTime(start.year, start.month, start.day);
    _time = TimeOfDay.fromDateTime(start);
    _repeat = r?.repeat ?? ReminderRepeat.once;
    _category = r?.category ?? ReminderCategory.other;
  }

  @override
  void dispose() {
    _title.dispose();
    _note.dispose();
    super.dispose();
  }

  DateTime get _combined =>
      DateTime(_date.year, _date.month, _date.day, _time.hour, _time.minute);

  Future<void> _pickDate() async {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    final picked = await showDatePicker(
      context: context,
      initialDate: _date.isBefore(today) ? today : _date,
      firstDate: _date.isBefore(today) ? _date : today,
      lastDate: DateTime(now.year + 5),
      helpText: 'Choose a day',
    );
    if (picked != null) setState(() => _date = picked);
  }

  Future<void> _pickTime() async {
    final picked = await showTimePicker(
      context: context,
      initialTime: _time,
      helpText: 'Choose a time',
    );
    if (picked != null) setState(() => _time = picked);
  }

  Future<void> _save() async {
    final title = _title.text.trim();
    final note = _note.text.trim();

    if (title.isEmpty) {
      setState(() => _error = 'Please type what the reminder is for.');
      return;
    }
    // Repeating reminders just roll forward to their next occurrence, but
    // a one-time reminder in the past would never ring.
    // (Editing only the title of an old one is fine.)
    final existingWhen = widget.reminder;
    final timeChanged = existingWhen == null ||
        existingWhen.dateTime != _combined ||
        existingWhen.repeat != _repeat;
    if (_repeat == ReminderRepeat.once &&
        timeChanged &&
        _combined.isBefore(DateTime.now())) {
      setState(() => _error = 'That time has already passed. '
          'Please choose a later time.');
      return;
    }

    setState(() {
      _saving = true;
      _error = null;
    });

    // Ask in context, the first time it matters.
    if (await NotificationService.notificationsEnabled() == false) {
      await NotificationService.requestPermission();
    }

    final store = ReminderStore.instance;
    final existing = widget.reminder;
    if (existing == null) {
      await store.add(
        title: title,
        note: note.isEmpty ? null : note,
        dateTime: _combined,
        repeat: _repeat,
        category: _category,
      );
    } else {
      await store.update(existing.copyWith(
        title: title,
        note: note.isEmpty ? null : note,
        clearNote: note.isEmpty,
        dateTime: _combined,
        repeat: _repeat,
        category: _category,
        // Moving a finished reminder to a new time makes it active again.
        completed: timeChanged ? false : existing.completed,
      ));
    }

    if (!mounted) return;
    Navigator.of(context).pop(true);
  }

  Future<void> _delete() async {
    final reminder = widget.reminder;
    if (reminder == null) return;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete this reminder?'),
        content: Text('"${reminder.title}" will be removed.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Keep it'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: context.colors.error,
              foregroundColor: context.colors.onError,
            ),
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;

    await ReminderStore.instance.delete(reminder);
    if (!mounted) return;
    Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) {
    final loc = MaterialLocalizations.of(context);

    return Scaffold(
      appBar: AppBar(
        title: Text(_isEditing ? 'Edit reminder' : 'New reminder'),
        actions: [
          if (_isEditing)
            IconButton(
              tooltip: 'Delete reminder',
              icon: const Icon(Icons.delete_outline_rounded),
              onPressed: _saving ? null : _delete,
            ),
        ],
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(
              Space.md, Space.sm, Space.md, Space.xl),
          children: [
            _label('What should I remind you about?'),
            TextField(
              controller: _title,
              autofocus: !_isEditing,
              textCapitalization: TextCapitalization.sentences,
              textInputAction: TextInputAction.next,
              style: context.text.bodyLarge,
              decoration: const InputDecoration(
                hintText: 'e.g. Take blood pressure pills',
              ),
              onChanged: (_) {
                if (_error != null) setState(() => _error = null);
              },
            ),
            _label('Type'),
            Wrap(
              spacing: Space.sm,
              runSpacing: Space.sm,
              children: [
                for (final c in ReminderCategory.values)
                  ChoiceChip(
                    avatar: Icon(c.icon, size: 20),
                    label: Text(c.label),
                    selected: _category == c,
                    showCheckmark: false,
                    onSelected: (_) => setState(() => _category = c),
                  ),
              ],
            ),
            _label('How often?'),
            SegmentedButton<ReminderRepeat>(
              segments: [
                for (final r in ReminderRepeat.values)
                  ButtonSegment(value: r, label: Text(r.label)),
              ],
              selected: {_repeat},
              showSelectedIcon: false,
              onSelectionChanged: (s) => setState(() => _repeat = s.first),
            ),
            _label(switch (_repeat) {
              ReminderRepeat.once => 'When?',
              ReminderRepeat.daily => 'Starting on',
              ReminderRepeat.weekly => 'Starting on (repeats that weekday)',
            }),
            Row(
              children: [
                Expanded(
                  child: _PickerButton(
                    icon: Icons.calendar_today_rounded,
                    label: describeDay(context, _date),
                    semanticsLabel: 'Day: ${loc.formatFullDate(_date)}',
                    onPressed: _pickDate,
                  ),
                ),
                const SizedBox(width: Space.sm + 4),
                Expanded(
                  child: _PickerButton(
                    icon: Icons.schedule_rounded,
                    label: loc.formatTimeOfDay(_time),
                    semanticsLabel: 'Time: ${loc.formatTimeOfDay(_time)}',
                    onPressed: _pickTime,
                  ),
                ),
              ],
            ),
            _label('Note (optional)'),
            TextField(
              controller: _note,
              minLines: 2,
              maxLines: 4,
              textCapitalization: TextCapitalization.sentences,
              style: context.text.bodyLarge,
              decoration: const InputDecoration(
                hintText: 'e.g. Two tablets with water',
              ),
            ),
            const SizedBox(height: Space.lg),
            if (_error != null) ...[
              FormErrorBanner(_error!),
              const SizedBox(height: Space.md),
            ],
            PrimaryButton(
              label: _isEditing ? 'Save changes' : 'Save reminder',
              busyLabel: 'Saving…',
              icon: Icons.check_rounded,
              busy: _saving,
              onPressed: _save,
            ),
          ],
        ),
      ),
    );
  }

  Widget _label(String text) => Padding(
        padding: const EdgeInsets.fromLTRB(Space.xs, Space.lg, 0, Space.sm),
        child: Text(text, style: context.text.titleMedium),
      );
}

class _PickerButton extends StatelessWidget {
  const _PickerButton({
    required this.icon,
    required this.label,
    required this.semanticsLabel,
    required this.onPressed,
  });

  final IconData icon;
  final String label;
  final String semanticsLabel;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: semanticsLabel,
      excludeSemantics: true,
      child: SizedBox(
        height: Space.touchLarge,
        child: OutlinedButton.icon(
          onPressed: onPressed,
          icon: Icon(icon, size: 22),
          label: Text(label, overflow: TextOverflow.ellipsis),
        ),
      ),
    );
  }
}
