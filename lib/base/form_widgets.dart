import 'package:flutter/material.dart';

import '../theme.dart';

/// Error box shown above a form's main button. Stays visible (unlike a
/// snackbar) and is announced to screen readers.
class FormErrorBanner extends StatelessWidget {
  const FormErrorBanner(this.message, {super.key});

  final String message;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      liveRegion: true,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(Space.md),
        decoration: BoxDecoration(
          color: context.status.dangerContainer,
          borderRadius: BorderRadius.circular(Radii.md),
          border: Border.all(color: context.status.danger, width: 1.5),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            ExcludeSemantics(
              child: Icon(Icons.error_outline, color: context.status.danger),
            ),
            const SizedBox(width: Space.sm + 4),
            Expanded(
              child: Text(
                message,
                style: context.text.bodyLarge?.copyWith(
                  color: context.colors.onSurface,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Main form button: full width, 56dp tall, shows a spinner while busy.
class PrimaryButton extends StatelessWidget {
  const PrimaryButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.busy = false,
    this.busyLabel,
    this.icon,
  });

  final String label;
  final String? busyLabel;
  final VoidCallback? onPressed;
  final bool busy;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: double.infinity,
      height: Space.touchLarge,
      child: FilledButton(
        onPressed: busy ? null : onPressed,
        child: Row(
          mainAxisAlignment: MainAxisAlignment.center,
          mainAxisSize: MainAxisSize.min,
          children: [
            if (busy)
              SizedBox(
                width: 22,
                height: 22,
                child: CircularProgressIndicator(
                  strokeWidth: 2.5,
                  color: context.colors.onSurface.withValues(alpha: 0.6),
                ),
              )
            else if (icon != null)
              Icon(icon, size: 24),
            if (busy || icon != null) const SizedBox(width: Space.sm + 4),
            Flexible(
              child: Text(
                busy ? (busyLabel ?? label) : label,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
