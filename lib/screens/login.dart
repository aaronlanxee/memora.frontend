import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:memora/services/api_service.dart';
import 'package:memora/base/navbar.dart';
import 'package:memora/base/form_widgets.dart';
import 'package:memora/base/ui.dart';
import 'package:memora/screens/register.dart';
import 'package:memora/theme.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final TextEditingController _usernameController =
  TextEditingController();

  final TextEditingController _passwordController =
  TextEditingController();

  bool _isLoading = false;
  bool _obscurePassword = true;

  // Inline errors (stay visible until the user fixes them)
  String? _usernameError;
  String? _passwordError;
  String? _formError;

  void _showFormError(String message) {
    if (!mounted) return;
    setState(() => _formError = message);
  }

  Future<void> _login() async {
    final username = _usernameController.text.trim();
    final password = _passwordController.text;

    setState(() {
      _usernameError = username.isEmpty ? 'Please enter your username.' : null;
      _passwordError = password.isEmpty ? 'Please enter your password.' : null;
      _formError = null;
    });

    if (username.isEmpty || password.isEmpty) {
      return;
    }

    setState(() {
      _isLoading = true;
    });

    try {
      final response = await ApiService.dio.post(
        '/api/login/',
        data: {
          'username': username,
          'password': password,
        },
      );

      if (!mounted) return;

      final data = response.data;

      if (data is Map) {
        final message = data['message']?.toString();
        final error = data['error']?.toString();

        if (response.statusCode == 200 &&
            message == 'Login successful') {
          Navigator.of(context).pushReplacement(
            MaterialPageRoute(
              builder: (context) =>
              const NavBar(),
            ),
          );
        } else {
          _showFormError(error ?? message ?? 'Login failed.');
        }
      } else {
        _showFormError('Invalid response from server.');
      }
    } on DioException catch (e) {
      if (!mounted) return;

      String errorMessage = 'Unable to connect to the server.';

      if (e.response?.statusCode == 401) {
        final data = e.response?.data;

        if (data is Map) {
          errorMessage = data['error']?.toString() ??
              data['message']?.toString() ??
              'Invalid username or password.';
        } else {
          errorMessage = 'Invalid username or password.';
        }
      } else if (e.response?.statusCode == 400) {
        final data = e.response?.data;

        if (data is Map) {
          errorMessage = data['error']?.toString() ??
              data['message']?.toString() ??
              'Invalid login request.';
        } else {
          errorMessage = 'Invalid login request.';
        }
      } else if (e.response != null) {
        errorMessage =
        'Server error: ${e.response?.statusCode}';
      } else {
        errorMessage = e.message ?? errorMessage;
      }

      _showFormError(errorMessage);
    } catch (e) {
      _showFormError('Unexpected error: $e');
    } finally {
      if (mounted) {
        setState(() {
          _isLoading = false;
        });
      }
    }
  }

  @override
  void dispose() {
    _usernameController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(
              horizontal: Space.lg,
              vertical: Space.xl,
            ),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: AutofillGroup(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Center(child: MemoraMark(size: 80)),
                    const SizedBox(height: Space.lg),
                    Semantics(
                      header: true,
                      child: Text(
                        'Welcome to Memora',
                        textAlign: TextAlign.center,
                        style: context.text.headlineMedium,
                      ),
                    ),
                    const SizedBox(height: Space.sm),
                    Text(
                      'Sign in to find your things.',
                      textAlign: TextAlign.center,
                      style: context.text.bodyLarge?.copyWith(
                        color: context.colors.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: Space.xl),

                    TextField(
                      controller: _usernameController,
                      enabled: !_isLoading,
                      textInputAction: TextInputAction.next,
                      autofillHints: const [AutofillHints.username],
                      autocorrect: false,
                      style: context.text.bodyLarge,
                      onChanged: (_) {
                        if (_usernameError != null) {
                          setState(() => _usernameError = null);
                        }
                      },
                      decoration: InputDecoration(
                        labelText: 'Username',
                        prefixIcon: const Icon(Icons.person_outline),
                        errorText: _usernameError,
                      ),
                    ),

                    const SizedBox(height: Space.md),

                    TextField(
                      controller: _passwordController,
                      enabled: !_isLoading,
                      obscureText: _obscurePassword,
                      autofillHints: const [AutofillHints.password],
                      textInputAction: TextInputAction.done,
                      style: context.text.bodyLarge,
                      onChanged: (_) {
                        if (_passwordError != null) {
                          setState(() => _passwordError = null);
                        }
                      },
                      onSubmitted: (_) {
                        if (!_isLoading) {
                          _login();
                        }
                      },
                      decoration: InputDecoration(
                        labelText: 'Password',
                        prefixIcon: const Icon(Icons.lock_outline),
                        errorText: _passwordError,
                        suffixIcon: IconButton(
                          tooltip: _obscurePassword
                              ? 'Show password'
                              : 'Hide password',
                          icon: Icon(
                            _obscurePassword
                                ? Icons.visibility_outlined
                                : Icons.visibility_off_outlined,
                          ),
                          onPressed: () {
                            setState(() {
                              _obscurePassword = !_obscurePassword;
                            });
                          },
                        ),
                      ),
                    ),

                    const SizedBox(height: Space.lg),

                    if (_formError != null) ...[
                      FormErrorBanner(_formError!),
                      const SizedBox(height: Space.md),
                    ],

                    PrimaryButton(
                      label: 'Sign in',
                      busyLabel: 'Signing in...',
                      busy: _isLoading,
                      onPressed: _login,
                    ),

                    const SizedBox(height: Space.md),

                    // Wrap (not Row): with very large text the link moves
                    // to the next line instead of overflowing
                    Wrap(
                      alignment: WrapAlignment.center,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          "Don't have an account?",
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
                                builder: (context) =>
                                const RegisterScreen(),
                              ),
                            );
                          },
                          child: const Text('Create one'),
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
