import 'package:flutter/material.dart';
import 'package:memora/base/ui.dart';
import 'package:memora/models/reminder.dart';
import 'package:memora/screens/reminder_editor.dart';
import 'package:memora/services/notification_service.dart';
import 'package:memora/services/reminder_store.dart';
import 'package:memora/theme.dart';

class RemindersScreen extends StatefulWidget {
  const RemindersScreen({super.key});

  @override
  State<RemindersScreen> createState() => _RemindersScreenState();
}

class _RemindersScreenState extends State<RemindersScreen>
    with WidgetsBindingObserver {
  final _store = ReminderStore.instance;

  /// Null = all good / unknown. Otherwise what the banner should fix.
  _PermissionIssue? _issue;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _store.load();
    _store.addListener(_checkPermissions);
    _checkPermissions();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _store.removeListener(_checkPermissions);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // The user may come back from the system settings page.
    if (state == AppLifecycleState.resumed) {
      _checkPermissions();
      setState(() {}); // refresh "Today" / "Overdue" grouping
    }
  }

  Future<void> _checkPermissions() async {
    // Only nag once there is something that needs to ring.
    final hasActive = _store.reminders
        .any((r) => !r.completed && r.nextOccurrence() != null);
    _PermissionIssue? issue;
    if (hasActive) {
      if (await NotificationService.notificationsEnabled() == false) {
        issue = _PermissionIssue.notifications;
      } else if (!await NotificationService.canScheduleExact()) {
        issue = _PermissionIssue.exactAlarms;
      }
    }
    if (mounted && issue != _issue) setState(() => _issue = issue);
  }

  Future<void> _fixPermission() async {
    switch (_issue) {
      case _PermissionIssue.notifications:
        await NotificationService.requestPermission();
      case _PermissionIssue.exactAlarms:
        await NotificationService.requestExactAlarms();
      case null:
        return;
    }
    await _checkPermissions();
    // Re-schedule so the new permission (e.g. exact timing) takes effect.
    for (final r in _store.reminders) {
      await NotificationService.schedule(r);
    }
  }

  Future<void> _openEditor([Reminder? reminder]) async {
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => ReminderEditorScreen(reminder: reminder),
    ));
  }

  Future<void> _toggleDone(Reminder r) async {
    final done = !r.completed;
    await _store.setCompleted(r, done);
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(
        content: Text(done ? 'Marked "${r.title}" as done.' : 'Moved back.'),
        action: done
            ? SnackBarAction(
                label: 'Undo',
                onPressed: () => _store.setCompleted(r, false),
              )
            : null,
      ));
  }

  Future<void> _deleteWithUndo(Reminder r) async {
    final removed = await _store.delete(r);
    if (removed == null || !mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(
        content: Text('Deleted "${r.title}".'),
        action: SnackBarAction(
          label: 'Undo',
          onPressed: () => _store.restore(removed),
        ),
      ));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const ScreenHeader(
              title: 'Reminders',
              subtitle: 'Things coming up',
            ),
            Expanded(
              child: ListenableBuilder(
                listenable: _store,
                builder: (context, _) => _buildBody(),
              ),
            ),
          ],
        ),
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _openEditor(),
        icon: const Icon(Icons.add_rounded, size: 28),
        label: const Text('Add reminder'),
      ),
    );
  }

  Widget _buildBody() {
    if (!_store.isLoaded) {
      return const Center(child: CircularProgressIndicator());
    }

    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    final tomorrow = DateTime(now.year, now.month, now.day + 1);

    final overdue = <Reminder>[];
    final todays = <(Reminder, DateTime)>[];
    final upcoming = <(Reminder, DateTime)>[];
    final done = <Reminder>[];

    for (final r in _store.reminders) {
      if (r.completed) {
        done.add(r);
      } else if (r.isOverdue(now)) {
        overdue.add(r);
      } else {
        final next = r.nextOccurrence(now);
        if (next == null) continue;
        (next.isBefore(tomorrow) && !next.isBefore(today) ? todays : upcoming)
            .add((r, next));
      }
    }

    overdue.sort((a, b) => a.dateTime.compareTo(b.dateTime));
    todays.sort((a, b) => a.$2.compareTo(b.$2));
    upcoming.sort((a, b) => a.$2.compareTo(b.$2));
    done.sort((a, b) => b.dateTime.compareTo(a.dateTime));

    if (_store.reminders.isEmpty) {
      return StateMessage(
        icon: Icons.notifications_none_rounded,
        title: 'No reminders yet',
        message: 'Add one for medicine, appointments, or anything you '
            'want help remembering. Memora will notify you at the right time.',
        action: FilledButton.icon(
          onPressed: () => _openEditor(),
          icon: const Icon(Icons.add_rounded),
          label: const Text('Add your first reminder'),
        ),
      );
    }

    final children = <Widget>[
      if (_issue != null) _PermissionBanner(issue: _issue!, onFix: _fixPermission),
      if (overdue.isNotEmpty) ...[
        const SectionLabel('Missed'),
        for (final r in overdue) _card(r, r.dateTime, overdue: true),
      ],
      if (todays.isNotEmpty) ...[
        const SectionLabel('Today'),
        for (final (r, at) in todays) _card(r, at),
      ],
      if (upcoming.isNotEmpty) ...[
        const SectionLabel('Coming up'),
        for (final (r, at) in upcoming) _card(r, at),
      ],
      if (overdue.isEmpty && todays.isEmpty && upcoming.isEmpty)
        Padding(
          padding: const EdgeInsets.symmetric(vertical: Space.lg),
          child: Text(
            'All done! Nothing else coming up.',
            textAlign: TextAlign.center,
            style: context.text.bodyLarge
                ?.copyWith(color: context.colors.onSurfaceVariant),
          ),
        ),
      if (done.isNotEmpty) ...[
        const SectionLabel('Done'),
        for (final r in done) _card(r, r.dateTime),
      ],
    ];

    return ReadableWidth(
      child: ListView.separated(
        padding: const EdgeInsets.fromLTRB(Space.md, 0, Space.md, 112),
        itemCount: children.length,
        separatorBuilder: (_, _) => const SizedBox(height: Space.sm),
        itemBuilder: (_, i) => children[i],
      ),
    );
  }

  Widget _card(Reminder r, DateTime at, {bool overdue = false}) {
    return Dismissible(
      key: ValueKey('reminder-${r.id}'),
      direction: DismissDirection.endToStart,
      background: Container(
        alignment: Alignment.centerRight,
        padding: const EdgeInsets.symmetric(horizontal: Space.lg),
        decoration: BoxDecoration(
          color: context.status.dangerContainer,
          borderRadius: BorderRadius.circular(Radii.md),
        ),
        child: Icon(Icons.delete_outline_rounded,
            color: context.status.danger, size: 28),
      ),
      onDismissed: (_) => _deleteWithUndo(r),
      child: _ReminderCard(
        reminder: r,
        when: describeReminderTime(context, r, at: at),
        overdue: overdue,
        onTap: () => _openEditor(r),
        onToggleDone: r.isRepeating ? null : () => _toggleDone(r),
      ),
    );
  }
}

enum _PermissionIssue { notifications, exactAlarms }

class _PermissionBanner extends StatelessWidget {
  const _PermissionBanner({required this.issue, required this.onFix});

  final _PermissionIssue issue;
  final VoidCallback onFix;

  @override
  Widget build(BuildContext context) {
    final (title, body, button) = switch (issue) {
      _PermissionIssue.notifications => (
          'Notifications are off',
          'Memora cannot alert you when a reminder is due.',
          'Turn on',
        ),
      _PermissionIssue.exactAlarms => (
          'Reminders may arrive late',
          'Allow "Alarms & reminders" so they ring on time.',
          'Allow',
        ),
    };

    return Semantics(
      liveRegion: true,
      child: Container(
        margin: const EdgeInsets.only(top: Space.sm),
        padding: const EdgeInsets.all(Space.md),
        decoration: BoxDecoration(
          color: context.status.warningContainer,
          borderRadius: BorderRadius.circular(Radii.md),
          border: Border.all(color: context.status.warning, width: 1.5),
        ),
        child: Row(
          children: [
            ExcludeSemantics(
              child: Icon(Icons.notifications_off_outlined,
                  color: context.status.warning),
            ),
            const SizedBox(width: Space.sm + 4),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: context.text.titleMedium),
                  Text(body, style: context.text.bodyMedium),
                ],
              ),
            ),
            const SizedBox(width: Space.sm),
            FilledButton(onPressed: onFix, child: Text(button)),
          ],
        ),
      ),
    );
  }
}

class _ReminderCard extends StatelessWidget {
  const _ReminderCard({
    required this.reminder,
    required this.when,
    required this.onTap,
    this.onToggleDone,
    this.overdue = false,
  });

  final Reminder reminder;
  final String when;
  final VoidCallback onTap;
  final VoidCallback? onToggleDone;
  final bool overdue;

  @override
  Widget build(BuildContext context) {
    final colors = context.colors;
    final done = reminder.completed;
    final timeColor = overdue ? context.status.warning : colors.onSurfaceVariant;

    return Card(
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(Space.md),
          child: Row(
            children: [
              ExcludeSemantics(
                child: Container(
                  width: 52,
                  height: 52,
                  decoration: BoxDecoration(
                    color: done
                        ? colors.surfaceContainerHighest
                        : colors.secondaryContainer,
                    borderRadius: BorderRadius.circular(Radii.sm),
                  ),
                  child: Icon(
                    reminder.category.icon,
                    size: 28,
                    color: done
                        ? colors.onSurfaceVariant
                        : colors.onSecondaryContainer,
                  ),
                ),
              ),
              const SizedBox(width: Space.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      reminder.title,
                      style: context.text.titleMedium?.copyWith(
                        decoration: done ? TextDecoration.lineThrough : null,
                        color: done ? colors.onSurfaceVariant : null,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Row(
                      children: [
                        ExcludeSemantics(
                          child: Icon(
                            reminder.isRepeating
                                ? Icons.repeat_rounded
                                : overdue
                                    ? Icons.warning_amber_rounded
                                    : Icons.schedule_rounded,
                            size: 18,
                            color: timeColor,
                          ),
                        ),
                        const SizedBox(width: Space.xs + 2),
                        Flexible(
                          child: Text(
                            overdue ? 'Missed · $when' : when,
                            style: context.text.bodyMedium
                                ?.copyWith(color: timeColor),
                          ),
                        ),
                      ],
                    ),
                    if (reminder.note?.isNotEmpty == true) ...[
                      const SizedBox(height: 2),
                      Text(
                        reminder.note!,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: context.text.bodyMedium
                            ?.copyWith(color: colors.onSurfaceVariant),
                      ),
                    ],
                  ],
                ),
              ),
              if (onToggleDone != null)
                IconButton(
                  tooltip: done ? 'Mark as not done' : 'Mark as done',
                  iconSize: 32,
                  constraints: const BoxConstraints(
                    minWidth: Space.touch,
                    minHeight: Space.touch,
                  ),
                  onPressed: onToggleDone,
                  icon: Icon(
                    done
                        ? Icons.check_circle_rounded
                        : Icons.radio_button_unchecked_rounded,
                    color: done ? context.status.success : colors.outline,
                  ),
                )
              else
                ExcludeSemantics(
                  child: Icon(
                    Icons.chevron_right_rounded,
                    color: colors.onSurfaceVariant,
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
