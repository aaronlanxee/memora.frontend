import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_timezone/flutter_timezone.dart';
import 'package:timezone/data/latest_all.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

import '../models/reminder.dart';

/// Schedules the on-device notifications that make reminders fire, even
/// when the app is closed. Everything here fails soft: if the platform
/// refuses, reminders still live in the list.
class NotificationService {
  NotificationService._();

  static final FlutterLocalNotificationsPlugin _plugin =
      FlutterLocalNotificationsPlugin();

  static Future<void>? _initFuture;
  static bool _ready = false;

  static const _details = NotificationDetails(
    android: AndroidNotificationDetails(
      'memora_reminders',
      'Reminders',
      channelDescription: 'Reminders you set in Memora',
      importance: Importance.max,
      priority: Priority.high,
      category: AndroidNotificationCategory.reminder,
    ),
    iOS: DarwinNotificationDetails(
      presentAlert: true,
      presentSound: true,
      presentBanner: true,
      presentList: true,
    ),
  );

  static Future<void> init() => _initFuture ??= _init();

  static Future<void> _init() async {
    if (kIsWeb) return;
    try {
      tzdata.initializeTimeZones();
      try {
        final local = await FlutterTimezone.getLocalTimezone();
        tz.setLocalLocation(tz.getLocation(local.identifier));
      } catch (e) {
        debugPrint('TIMEZONE LOOKUP FAILED, USING UTC: $e');
      }

      await _plugin.initialize(
        settings: const InitializationSettings(
          android: AndroidInitializationSettings('@mipmap/ic_launcher'),
          // Ask for permission in context (when the first reminder is
          // saved), not on app launch.
          iOS: DarwinInitializationSettings(
            requestAlertPermission: false,
            requestSoundPermission: false,
            requestBadgePermission: false,
          ),
        ),
      );
      _ready = true;
    } catch (e) {
      debugPrint('NOTIFICATION INIT ERROR: $e');
    }
  }

  static AndroidFlutterLocalNotificationsPlugin? get _android =>
      _plugin.resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin>();

  static IOSFlutterLocalNotificationsPlugin? get _ios =>
      _plugin.resolvePlatformSpecificImplementation<
          IOSFlutterLocalNotificationsPlugin>();

  /// Whether the user currently allows notifications. Null if unknown.
  static Future<bool?> notificationsEnabled() async {
    await init();
    if (!_ready) return null;
    try {
      if (_android != null) return await _android!.areNotificationsEnabled();
      if (_ios != null) {
        final perms = await _ios!.checkPermissions();
        return perms?.isEnabled;
      }
    } catch (e) {
      debugPrint('NOTIFICATION PERMISSION CHECK ERROR: $e');
    }
    return null;
  }

  /// Shows the system permission prompt. Returns true if granted.
  static Future<bool> requestPermission() async {
    await init();
    if (!_ready) return false;
    try {
      if (_android != null) {
        return await _android!.requestNotificationsPermission() ?? false;
      }
      if (_ios != null) {
        return await _ios!.requestPermissions(
              alert: true,
              sound: true,
              badge: true,
            ) ??
            false;
      }
    } catch (e) {
      debugPrint('NOTIFICATION PERMISSION REQUEST ERROR: $e');
    }
    return false;
  }

  /// Android 12+: whether reminders can fire at the exact minute. Without
  /// it, Android may deliver them a few minutes late.
  static Future<bool> canScheduleExact() async {
    await init();
    if (!_ready || _android == null) return true;
    try {
      return await _android!.canScheduleExactNotifications() ?? false;
    } catch (_) {
      return false;
    }
  }

  /// Opens the Android "Alarms & reminders" settings page.
  static Future<void> requestExactAlarms() async {
    await init();
    try {
      await _android?.requestExactAlarmsPermission();
    } catch (e) {
      debugPrint('EXACT ALARM REQUEST ERROR: $e');
    }
  }

  /// Replaces any notification already scheduled for [reminder].
  static Future<void> schedule(Reminder reminder) async {
    await init();
    if (!_ready) return;
    await cancel(reminder.id);

    if (reminder.completed) return;
    final next = reminder.nextOccurrence();
    if (next == null) return;

    final mode = await canScheduleExact()
        ? AndroidScheduleMode.exactAllowWhileIdle
        : AndroidScheduleMode.inexactAllowWhileIdle;

    try {
      await _plugin.zonedSchedule(
        id: reminder.id,
        scheduledDate: tz.TZDateTime.from(next, tz.local),
        notificationDetails: _details,
        androidScheduleMode: mode,
        title: reminder.title,
        body: reminder.note?.isNotEmpty == true
            ? reminder.note
            : 'Reminder from Memora',
        payload: 'reminder:${reminder.id}',
        matchDateTimeComponents: switch (reminder.repeat) {
          ReminderRepeat.once => null,
          ReminderRepeat.daily => DateTimeComponents.time,
          ReminderRepeat.weekly => DateTimeComponents.dayOfWeekAndTime,
        },
      );
    } catch (e) {
      debugPrint('SCHEDULE REMINDER ERROR: $e');
    }
  }

  static Future<void> cancel(int id) async {
    await init();
    if (!_ready) return;
    try {
      await _plugin.cancel(id: id);
    } catch (e) {
      debugPrint('CANCEL REMINDER ERROR: $e');
    }
  }
}
