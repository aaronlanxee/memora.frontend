import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:memora/base/ui.dart';
import 'package:memora/services/api_service.dart';
import 'package:memora/theme.dart';
import 'login.dart';

class CaregiverSettingsScreen extends StatefulWidget {
  const CaregiverSettingsScreen({super.key});

  @override
  State<CaregiverSettingsScreen> createState() => _CaregiverSettingsScreenState();
}

class _CaregiverSettingsScreenState extends State<CaregiverSettingsScreen> {
  bool _notificationsEnabled = true;
  bool _locationSharing = false;
  bool _emergencyAlerts = true;
  bool _isLoggingOut = false;

  void _showError(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message)),
    );
  }

  Future<void> _logout() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        icon: Icon(Icons.logout_rounded, color: context.colors.primary),
        title: const Text('Sign out?'),
        content: const Text(
          'You will need your username and password to sign in again.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Sign out'),
          ),
        ],
      ),
    );

    if (confirmed != true || !mounted) return;

    setState(() => _isLoggingOut = true);

    try {
      final response = await ApiService.dio.post(
        '/api/logout/',
        data: {},
      );

      if (response.statusCode == 200) {
        final responseData = response.data;
        final message = responseData['message'] as String?;

        if (message == 'Logged out successfully') {
          if (mounted) {
            Navigator.of(context).pushReplacement(
              MaterialPageRoute(
                builder: (context) => const LoginScreen(),
              ),
            );
          }
        } else {
          _showError('Sign out failed: $message');
        }
      } else {
        _showError('Could not reach the server (${response.statusCode}).');
      }
    } on DioException catch (e) {
      _showError('Error: ${e.message}');
    } catch (e) {
      _showError('Error: $e');
    } finally {
      if (mounted) {
        setState(() => _isLoggingOut = false);
      }
    }
  }

  Widget _group(List<Widget> tiles) {
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          for (int i = 0; i < tiles.length; i++) ...[
            if (i > 0)
              Divider(
                height: 1,
                indent: 72,
                color: context.colors.outlineVariant,
              ),
            tiles[i],
          ],
        ],
      ),
    );
  }

  Widget _leadingIcon(IconData icon, {Color? color}) {
    return ExcludeSemantics(
      child: Container(
        width: 44,
        height: 44,
        decoration: BoxDecoration(
          color: context.colors.primaryContainer,
          borderRadius: BorderRadius.circular(Radii.sm),
        ),
        child: Icon(
          icon,
          color: color ?? context.colors.onPrimaryContainer,
        ),
      ),
    );
  }

  Widget _switchTile({
    required IconData icon,
    required String title,
    required String subtitle,
    required bool value,
    required ValueChanged<bool> onChanged,
  }) {
    return SwitchListTile(
      secondary: _leadingIcon(icon),
      title: Text(title),
      subtitle: Text(subtitle),
      value: value,
      onChanged: onChanged,
    );
  }

  Widget _linkTile({
    required IconData icon,
    required String title,
    VoidCallback? onTap,
  }) {
    return ListTile(
      leading: _leadingIcon(icon),
      title: Text(title),
      trailing: const Icon(Icons.chevron_right_rounded),
      onTap: onTap,
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: ListView(
          padding: const EdgeInsets.only(bottom: Space.xl),
          children: [
            const ScreenHeader(
              title: 'Settings',
              subtitle: 'Preferences for you and your caregiver',
            ),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: Space.md),
              child: ReadableWidth(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const SectionLabel('Caregiver preferences'),
                    _group([
                      _switchTile(
                        icon: Icons.notifications_outlined,
                        title: 'Notifications',
                        subtitle: 'Receive alerts and updates',
                        value: _notificationsEnabled,
                        onChanged: (value) =>
                            setState(() => _notificationsEnabled = value),
                      ),
                      _switchTile(
                        icon: Icons.location_on_outlined,
                        title: 'Location sharing',
                        subtitle: 'Share location with trusted contacts',
                        value: _locationSharing,
                        onChanged: (value) =>
                            setState(() => _locationSharing = value),
                      ),
                      _switchTile(
                        icon: Icons.warning_amber_rounded,
                        title: 'Emergency alerts',
                        subtitle: 'Send automatic alerts in emergencies',
                        value: _emergencyAlerts,
                        onChanged: (value) =>
                            setState(() => _emergencyAlerts = value),
                      ),
                    ]),

                    const SectionLabel('Account'),
                    _group([
                      _linkTile(
                        icon: Icons.person_outline,
                        title: 'Caregiver profile',
                        onTap: () {
                          // TODO: Navigate to profile screen
                        },
                      ),
                      _linkTile(
                        icon: Icons.shield_outlined,
                        title: 'Privacy & security',
                        onTap: () {
                          // TODO: Navigate to privacy settings
                        },
                      ),
                    ]),

                    const SizedBox(height: Space.lg),

                    OutlinedButton.icon(
                      onPressed: _isLoggingOut ? null : _logout,
                      icon: _isLoggingOut
                          ? const SizedBox(
                        width: 20,
                        height: 20,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                          : Icon(
                        Icons.logout_rounded,
                        color: context.status.danger,
                      ),
                      label: Text(
                        _isLoggingOut ? 'Signing out...' : 'Sign out',
                        style: TextStyle(color: context.status.danger),
                      ),
                      style: OutlinedButton.styleFrom(
                        side: BorderSide(
                          color: context.status.danger,
                          width: 1.5,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
