import 'package:flutter/material.dart';

/// How often a reminder comes back.
enum ReminderRepeat {
  once('Once'),
  daily('Every day'),
  weekly('Every week');

  const ReminderRepeat(this.label);
  final String label;

  static ReminderRepeat fromName(String? name) => ReminderRepeat.values
      .firstWhere((r) => r.name == name, orElse: () => ReminderRepeat.once);
}

/// What the reminder is about. Drives the icon on the card.
enum ReminderCategory {
  medication('Medication', Icons.medication_outlined),
  appointment('Appointment', Icons.local_hospital_outlined),
  meal('Meal', Icons.restaurant_outlined),
  shopping('Shopping', Icons.shopping_cart_outlined),
  call('Call someone', Icons.call_outlined),
  other('Other', Icons.notifications_none_rounded);

  const ReminderCategory(this.label, this.icon);
  final String label;
  final IconData icon;

  static ReminderCategory fromName(String? name) =>
      ReminderCategory.values.firstWhere(
        (c) => c.name == name,
        orElse: () => ReminderCategory.other,
      );
}

@immutable
class Reminder {
  const Reminder({
    required this.id,
    required this.title,
    required this.dateTime,
    this.note,
    this.repeat = ReminderRepeat.once,
    this.category = ReminderCategory.other,
    this.completed = false,
  });

  /// Also used as the notification id, so it must fit in 32 bits.
  final int id;
  final String title;
  final String? note;

  /// For [ReminderRepeat.once] the exact moment. For repeating reminders
  /// the first occurrence: its time of day (and weekday, for weekly) is
  /// what repeats.
  final DateTime dateTime;
  final ReminderRepeat repeat;
  final ReminderCategory category;

  /// Only meaningful for one-time reminders.
  final bool completed;

  bool get isRepeating => repeat != ReminderRepeat.once;

  /// The next time this reminder fires at or after [now], or null when a
  /// one-time reminder is already in the past.
  DateTime? nextOccurrence([DateTime? now]) {
    now ??= DateTime.now();
    switch (repeat) {
      case ReminderRepeat.once:
        return dateTime.isBefore(now) ? null : dateTime;
      case ReminderRepeat.daily:
        var next = DateTime(now.year, now.month, now.day, dateTime.hour,
            dateTime.minute);
        if (next.isBefore(now)) {
          next = DateTime(next.year, next.month, next.day + 1, next.hour,
              next.minute);
        }
        return dateTime.isAfter(next) ? dateTime : next;
      case ReminderRepeat.weekly:
        final daysAhead = (dateTime.weekday - now.weekday) % 7;
        var next = DateTime(now.year, now.month, now.day + daysAhead,
            dateTime.hour, dateTime.minute);
        if (next.isBefore(now)) {
          next = DateTime(next.year, next.month, next.day + 7, next.hour,
              next.minute);
        }
        return dateTime.isAfter(next) ? dateTime : next;
    }
  }

  /// A one-time reminder whose moment passed without being ticked off.
  bool isOverdue([DateTime? now]) =>
      repeat == ReminderRepeat.once &&
      !completed &&
      dateTime.isBefore(now ?? DateTime.now());

  Reminder copyWith({
    String? title,
    String? note,
    bool clearNote = false,
    DateTime? dateTime,
    ReminderRepeat? repeat,
    ReminderCategory? category,
    bool? completed,
  }) {
    return Reminder(
      id: id,
      title: title ?? this.title,
      note: clearNote ? null : (note ?? this.note),
      dateTime: dateTime ?? this.dateTime,
      repeat: repeat ?? this.repeat,
      category: category ?? this.category,
      completed: completed ?? this.completed,
    );
  }

  Map<String, dynamic> toJson() => {
        'id': id,
        'title': title,
        if (note != null) 'note': note,
        'date_time': dateTime.toIso8601String(),
        'repeat': repeat.name,
        'category': category.name,
        'completed': completed,
      };

  factory Reminder.fromJson(Map<String, dynamic> json) => Reminder(
        id: json['id'] as int,
        title: json['title'] as String,
        note: json['note'] as String?,
        dateTime: DateTime.parse(json['date_time'] as String),
        repeat: ReminderRepeat.fromName(json['repeat'] as String?),
        category: ReminderCategory.fromName(json['category'] as String?),
        completed: json['completed'] as bool? ?? false,
      );
}
