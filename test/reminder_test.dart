import 'package:flutter_test/flutter_test.dart';
import 'package:memora/models/reminder.dart';

void main() {
  // Wednesday 10 June 2026, 12:00.
  final now = DateTime(2026, 6, 10, 12);

  Reminder make(DateTime at, ReminderRepeat repeat) =>
      Reminder(id: 1, title: 't', dateTime: at, repeat: repeat);

  group('nextOccurrence', () {
    test('once: future time is returned as is', () {
      final at = DateTime(2026, 6, 11, 9);
      expect(make(at, ReminderRepeat.once).nextOccurrence(now), at);
    });

    test('once: past time has no next occurrence and is overdue', () {
      final r = make(DateTime(2026, 6, 10, 9), ReminderRepeat.once);
      expect(r.nextOccurrence(now), isNull);
      expect(r.isOverdue(now), isTrue);
      expect(r.copyWith(completed: true).isOverdue(now), isFalse);
    });

    test('daily: later today', () {
      final r = make(DateTime(2026, 6, 1, 18, 30), ReminderRepeat.daily);
      expect(r.nextOccurrence(now), DateTime(2026, 6, 10, 18, 30));
    });

    test('daily: already passed today rolls to tomorrow', () {
      final r = make(DateTime(2026, 6, 1, 9), ReminderRepeat.daily);
      expect(r.nextOccurrence(now), DateTime(2026, 6, 11, 9));
    });

    test('daily: start date in the future is respected', () {
      final r = make(DateTime(2026, 6, 20, 9), ReminderRepeat.daily);
      expect(r.nextOccurrence(now), DateTime(2026, 6, 20, 9));
    });

    test('weekly: same weekday as the start date', () {
      // 1 June 2026 is a Monday.
      final r = make(DateTime(2026, 6, 1, 10), ReminderRepeat.weekly);
      expect(r.nextOccurrence(now), DateTime(2026, 6, 15, 10));
    });

    test('weekly: today but already passed rolls a week', () {
      final r = make(DateTime(2026, 6, 3, 8), ReminderRepeat.weekly);
      expect(r.nextOccurrence(now), DateTime(2026, 6, 17, 8));
    });
  });

  test('json round trip', () {
    final r = Reminder(
      id: 7,
      title: 'Pills',
      note: 'With water',
      dateTime: DateTime(2026, 6, 10, 9),
      repeat: ReminderRepeat.weekly,
      category: ReminderCategory.medication,
    );
    final back = Reminder.fromJson(r.toJson());
    expect(back.id, 7);
    expect(back.title, 'Pills');
    expect(back.note, 'With water');
    expect(back.dateTime, r.dateTime);
    expect(back.repeat, ReminderRepeat.weekly);
    expect(back.category, ReminderCategory.medication);
    expect(back.completed, isFalse);
  });
}
