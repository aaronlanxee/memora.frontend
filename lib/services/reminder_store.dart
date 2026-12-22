import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';

import '../models/reminder.dart';
import 'notification_service.dart';

/// Keeps the user's reminders on the device (a JSON file in the app's
/// documents folder) and keeps scheduled notifications in sync with it.
///
/// The backend has no reminders endpoint yet; when it does, this is the
/// one place to add syncing.
class ReminderStore extends ChangeNotifier {
  ReminderStore._();

  static final ReminderStore instance = ReminderStore._();

  final List<Reminder> _reminders = [];
  Future<void>? _loadFuture;
  bool _loaded = false;

  bool get isLoaded => _loaded;
  List<Reminder> get reminders => List.unmodifiable(_reminders);

  Future<File> _file() async {
    final dir = await getApplicationDocumentsDirectory();
    return File('${dir.path}/reminders.json');
  }

  Future<void> load() => _loadFuture ??= _load();

  Future<void> _load() async {
    try {
      final file = await _file();
      if (await file.exists()) {
        final decoded = jsonDecode(await file.readAsString());
        if (decoded is List) {
          _reminders
            ..clear()
            ..addAll(decoded
                .whereType<Map>()
                .map((m) => Reminder.fromJson(Map<String, dynamic>.from(m))));
        }
      }
    } catch (e) {
      debugPrint('LOAD REMINDERS ERROR: $e');
    }
    _loaded = true;
    notifyListeners();

    // Re-sync notifications (covers time-zone changes and app updates).
    for (final r in _reminders) {
      await NotificationService.schedule(r);
    }
  }

  Future<void> _save() async {
    try {
      final file = await _file();
      final tmp = File('${file.path}.tmp');
      await tmp.writeAsString(
        jsonEncode(_reminders.map((r) => r.toJson()).toList()),
        flush: true,
      );
      await tmp.rename(file.path);
    } catch (e) {
      debugPrint('SAVE REMINDERS ERROR: $e');
    }
  }

  int _nextId() {
    var max = 0;
    for (final r in _reminders) {
      if (r.id > max) max = r.id;
    }
    return max + 1;
  }

  Future<Reminder> add({
    required String title,
    required DateTime dateTime,
    String? note,
    ReminderRepeat repeat = ReminderRepeat.once,
    ReminderCategory category = ReminderCategory.other,
  }) async {
    await load();
    final reminder = Reminder(
      id: _nextId(),
      title: title,
      note: note,
      dateTime: dateTime,
      repeat: repeat,
      category: category,
    );
    _reminders.add(reminder);
    notifyListeners();
    await _save();
    await NotificationService.schedule(reminder);
    return reminder;
  }

  Future<void> update(Reminder reminder) async {
    await load();
    final i = _reminders.indexWhere((r) => r.id == reminder.id);
    if (i == -1) return;
    _reminders[i] = reminder;
    notifyListeners();
    await _save();
    await NotificationService.schedule(reminder);
  }

  Future<void> setCompleted(Reminder reminder, bool completed) =>
      update(reminder.copyWith(completed: completed));

  /// Removes [reminder] and returns it so the caller can offer "Undo".
  Future<Reminder?> delete(Reminder reminder) async {
    await load();
    final i = _reminders.indexWhere((r) => r.id == reminder.id);
    if (i == -1) return null;
    final removed = _reminders.removeAt(i);
    notifyListeners();
    await _save();
    await NotificationService.cancel(removed.id);
    return removed;
  }

  /// Puts back a reminder removed by [delete].
  Future<void> restore(Reminder reminder) async {
    await load();
    if (_reminders.any((r) => r.id == reminder.id)) return;
    _reminders.add(reminder);
    notifyListeners();
    await _save();
    await NotificationService.schedule(reminder);
  }
}
