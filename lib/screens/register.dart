import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'login.dart';
import 'package:memora/services/api_service.dart';
import 'package:memora/base/form_widgets.dart';
import 'package:memora/base/ui.dart';
import 'package:memora/theme.dart';

class RegisterScreen extends StatefulWidget {
  const RegisterScreen({super.key});

  @override
  State<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends State<RegisterScreen> {
  final TextEditingController _usernameController = TextEditingController();
  final TextEditingController _passwordController = TextEditingController();
  final TextEditingController _confirmPasswordController = TextEditingController();
  final TextEditingController _emailController = TextEditingController();
  bool _isLoading = false;
  bool _obscurePassword = true;

  // Inline errors per field + one for the whole form
  final Map<String, String?> _errors = {};
  String? _formError;

  void _showFormError(String message) {
    if (!mounted) return;
    setState(() => _formError = message);
  }

  Future<void> _register() async {
    final username = _usernameController.text.trim();
    final password = _passwordController.text.trim();
    final confirmPassword = _confirmPasswordController.text.trim();
    final email = _emailController.text.trim();

    setState(() {
      _formError = null;
      _errors
        ..['username'] = username.isEmpty ? 'Please choose a username.' : null
        ..['email'] = email.isEmpty
            ? 'Please enter your email.'
            : (!email.contains('@') ? 'Please enter a valid email.' : null)
        ..['password'] = password.isEmpty ? 'Please choose a password.' : null
        ..['confirm'] = confirmPassword.isEmpty
            ? 'Please type the password again.'
            : (password != confirmPassword ? 'Passwords do not match.' : null);
    });

    if (_errors.values.any((error) => error != null)) {
      return;
    }

    setState(() => _isLoading = true);
    final uri = Uri.parse('${ApiService.dio.options.baseUrl}/api/register/');

    try {
      final response = await http.post(
        uri,
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({
          'username': username,
          'password': password,
          'email': email,
        }),
      );

      if (response.statusCode == 200 || response.statusCode == 201) {
        final responseData = jsonDecode(response.body);
        final message = responseData['message'] as String?;

        if (message == 'User created') {
          // Clear fields
          _usernameController.clear();
          _passwordController.clear();
          _confirmPasswordController.clear();
          _emailController.clear();

          if (mounted) {
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(
                content: Text('Account created. You can sign in now.'),
              ),
            );

            Navigator.of(context).pushReplacement(
              MaterialPageRoute(
                builder: (context) => const LoginScreen(),
              ),
            );
          }
        } else {
          _showFormError('Registration failed: $message');
        }
      } else {
        _showFormError('Failed to connect to server: ${response.statusCode}');
      }
    } catch (e) {
      _showFormError('Error: $e');
    } finally {
      if (mounted) {
        setState(() => _isLoading = false);
      }
    }
  }

  @override
  void dispose() {
    _usernameController.dispose();
    _passwordController.dispose();
    _confirmPasswordController.dispose();
    _emailController.dispose();
    super.dispose();
  }

  Widget _field({
    required String key,
    required TextEditingController controller,
    required String label,
    required IconData icon,
    List<String> autofill = const [],
    TextInputType? keyboard,
    bool obscure = false,
    String? helper,
    Widget? suffix,
    TextInputAction action = TextInputAction.next,
  }) {
    return TextField(
      controller: controller,
      enabled: !_isLoading,
      obscureText: obscure,
      keyboardType: keyboard,
      autofillHints: autofill,
      autocorrect: false,
      textInputAction: action,
      style: context.text.bodyLarge,
      onChanged: (_) {
        if (_errors[key] != null) setState(() => _errors[key] = null);
      },
      onSubmitted: action == TextInputAction.done
          ? (_) {
              if (!_isLoading) _register();
            }
          : null,
      decoration: InputDecoration(
        labelText: label,
        helperText: helper,
        prefixIcon: Icon(icon),
        suffixIcon: suffix,
        errorText: _errors[key],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final toggle = IconButton(
      tooltip: _obscurePassword ? 'Show password' : 'Hide password',
      icon: Icon(
        _obscurePassword
            ? Icons.visibility_outlined
            : Icons.visibility_off_outlined,
      ),
      onPressed: () => setState(() => _obscurePassword = !_obscurePassword),
    );

    return Scaffold(
      appBar: AppBar(
        title: const Text('Create account'),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(
            Space.lg,
            Space.sm,
            Space.lg,
            Space.xl,
          ),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: AutofillGroup(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Center(child: MemoraMark(size: 64)),
                    const SizedBox(height: Space.md),
                    Text(
                      'Set up Memora so it can help you find your '
                          'belongings.',
                      textAlign: TextAlign.center,
                      style: context.text.bodyLarge?.copyWith(
                        color: context.colors.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: Space.lg),

                    _field(
                      key: 'username',
                      controller: _usernameController,
                      label: 'Username',
                      icon: Icons.person_outline,
                      autofill: const [AutofillHints.newUsername],
                    ),
                    const SizedBox(height: Space.md),
                    _field(
                      key: 'email',
                      controller: _emailController,
                      label: 'Email',
                      icon: Icons.mail_outline,
                      keyboard: TextInputType.emailAddress,
                      autofill: const [AutofillHints.email],
                    ),
                    const SizedBox(height: Space.md),
                    _field(
                      key: 'password',
                      controller: _passwordController,
                      label: 'Password',
                      icon: Icons.lock_outline,
                      obscure: _obscurePassword,
                      autofill: const [AutofillHints.newPassword],
                      suffix: toggle,
                    ),
                    const SizedBox(height: Space.md),
                    _field(
                      key: 'confirm',
                      controller: _confirmPasswordController,
                      label: 'Confirm password',
                      icon: Icons.lock_outline,
                      obscure: _obscurePassword,
                      autofill: const [AutofillHints.newPassword],
                      action: TextInputAction.done,
                    ),

                    const SizedBox(height: Space.lg),

                    if (_formError != null) ...[
                      FormErrorBanner(_formError!),
                      const SizedBox(height: Space.md),
                    ],

                    PrimaryButton(
                      label: 'Create account',
                      busyLabel: 'Creating account...',
                      busy: _isLoading,
                      onPressed: _register,
                    ),

                    const SizedBox(height: Space.md),

                    Wrap(
                      alignment: WrapAlignment.center,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          'Already have an account?',
                          textAlign: TextAlign.center,
                          style: context.text.bodyLarge?.copyWith(
                            color: context.colors.onSurfaceVariant,
                          ),
                        ),
                        TextButton(
                          onPressed: _isLoading
                              ? null
                              : () {
                            Navigator.of(context).push(
                              MaterialPageRoute(
                                builder: (context) => const LoginScreen(),
                              ),
                            );
                          },
                          child: const Text('Sign in'),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
