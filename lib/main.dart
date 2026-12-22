
import 'package:flutter/material.dart';
import 'package:memora/services/api_service.dart';
import 'package:memora/services/notification_service.dart';
import 'package:memora/services/reminder_store.dart';
import 'package:memora/base/navbar.dart';
import 'package:memora/base/ui.dart';
import 'package:memora/screens/login.dart';
import 'package:memora/theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  await ApiService.setupSession();

  // Reminders are stored on the device; loading them also re-syncs the
  // scheduled notifications. Neither blocks the app from starting.
  NotificationService.init().then((_) => ReminderStore.instance.load());

  runApp(const MyApp());
}

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Memora',
      debugShowCheckedModeBanner: false,
      theme: memoraTheme(),
      darkTheme: memoraDarkTheme(),
      themeMode: ThemeMode.system,
      home: const AuthGate(),
    );
  }
}

class AuthGate extends StatefulWidget {
  const AuthGate({super.key});

  @override
  State<AuthGate> createState() => _AuthGateState();
}

class _AuthGateState extends State<AuthGate> {
  late Future<bool> sessionCheck;

  @override
  void initState() {
    super.initState();
    sessionCheck = ApiService.checkSession();
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<bool>(
      future: sessionCheck,
      builder: (context, snapshot) {
        if (snapshot.connectionState == ConnectionState.waiting) {
          return Scaffold(
            body: Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const MemoraMark(size: 88),
                  const SizedBox(height: Space.lg),
                  Text('Memora', style: context.text.headlineMedium),
                  const SizedBox(height: Space.lg),
                  const CircularProgressIndicator(),
                ],
              ),
            ),
          );
        }

        if (snapshot.data == true) {
          return const NavBar();
        }

        return const LoginScreen();
      },
    );
  }
}
