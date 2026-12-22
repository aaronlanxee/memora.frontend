import 'package:flutter/material.dart';

// =============================================================
// MEMORA DESIGN SYSTEM
// Generated with the UI UX Pro Max skill for an assistive,
// elder-friendly memory app:
//   style      Accessible & Ethical + Minimal (spacious, calm)
//   colour     Memora teal + warm yellow, all text pairs >= 4.5:1,
//              borders / meaningful icons >= 3:1 (light AND dark)
//   type       large, readable sizes (body 18, line height 1.5);
//              font: Atkinson Hyperlegible when bundled (see
//              kFontFamily), otherwise the platform font
//   touch      every control >= 48dp, 8dp spacing rhythm
//   motion     subtle, short (MemoraMotion)
//
// Screens must read colours from Theme.of(context).colorScheme /
// context.status, never hard-coded hex values, so light and dark
// mode both work.
// =============================================================

/// App font: Atkinson Hyperlegible, bundled in assets/fonts and
/// declared in pubspec.yaml. Set to null to use the platform font.
/// (The font has Regular and Bold only; w500/w600 render as the
/// closest of the two.)
// ignore: unnecessary_nullable_for_final_variable_declarations
const String? kFontFamily = 'AtkinsonHyperlegible';

// ---------- brand palette (light) ----------
const Color _teal = Color(0xFF0F6B63);
const Color _tealContainer = Color(0xFFD5EFEC);
const Color _onTealContainer = Color(0xFF0B3B37);
const Color _yellow = Color(0xFFF9DF77);
const Color _ink = Color(0xFF0D2926);
const Color _background = Color(0xFFF4FAF9);
const Color _onSurface = Color(0xFF10302D);
const Color _muted = Color(0xFF4A5D5B);
const Color _outline = Color(0xFF6F8E8A);
const Color _outlineVariant = Color(0xFFD7E7E5);
const Color _error = Color(0xFFC62828);

// ---------- brand palette (dark) ----------
const Color _tealDark = Color(0xFF5ED3C7);
const Color _onTealDark = Color(0xFF00332F);
const Color _tealContainerDark = Color(0xFF14403C);
const Color _onTealContainerDark = Color(0xFFCDEFEB);
const Color _surfaceDark = Color(0xFF0E1716);
const Color _cardDark = Color(0xFF172322);
const Color _onSurfaceDark = Color(0xFFE3EFED);
const Color _mutedDark = Color(0xFFA9BDBA);
const Color _outlineDark = Color(0xFF6E8C88);
const Color _outlineVariantDark = Color(0xFF2A3A38);
const Color _errorDark = Color(0xFFFF8A80);

// ---------- legacy names (kept so older code still compiles) ----------
const Color darkNavy = _ink;
const Color indigoPurple = _teal;
const Color pastelYellow = _yellow;
const Color white = Colors.white;
const Color mintBackground = _background;
const Color mintCard = _tealContainer;
const Color tealBorder = _outline;
const Color mutedText = _muted;

/// Spacing scale (8dp rhythm). Spacious density for older users.
class Space {
  static const double xs = 4;
  static const double sm = 8;
  static const double md = 16;
  static const double lg = 24;
  static const double xl = 32;
  static const double xxl = 48;

  /// Minimum touch target (Android 48dp; we use 56 for main actions)
  static const double touch = 48;
  static const double touchLarge = 56;
}

/// Corner radii
class Radii {
  static const double sm = 12;
  static const double md = 16;
  static const double lg = 24;
}

/// Motion tokens: short and calm. Respect reduced motion with
/// MemoraMotion.of(context).
class MemoraMotion {
  static const Duration fast = Duration(milliseconds: 150);
  static const Duration normal = Duration(milliseconds: 250);
  static const Curve curve = Curves.easeOutCubic;

  /// Duration to use, or zero when the user turned animations off.
  static Duration of(BuildContext context, [Duration d = normal]) {
    return MediaQuery.maybeDisableAnimationsOf(context) == true
        ? Duration.zero
        : d;
  }
}

/// Status colours (found live / last seen / not yours ...), per theme.
@immutable
class StatusColors extends ThemeExtension<StatusColors> {
  const StatusColors({
    required this.success,
    required this.onSuccessContainer,
    required this.successContainer,
    required this.warning,
    required this.warningContainer,
    required this.danger,
    required this.dangerContainer,
  });

  final Color success;
  final Color successContainer;
  final Color onSuccessContainer;
  final Color warning;
  final Color warningContainer;
  final Color danger;
  final Color dangerContainer;

  static const light = StatusColors(
    success: Color(0xFF1B7F3B),
    successContainer: Color(0xFFE3F4E8),
    onSuccessContainer: Color(0xFF0E4A22),
    warning: Color(0xFFB45309),
    warningContainer: Color(0xFFFDF0E1),
    danger: Color(0xFFC62828),
    dangerContainer: Color(0xFFFBE7E7),
  );

  static const dark = StatusColors(
    success: Color(0xFF6FD48D),
    successContainer: Color(0xFF15301E),
    onSuccessContainer: Color(0xFFC9F0D5),
    warning: Color(0xFFFFB74D),
    warningContainer: Color(0xFF33240F),
    danger: Color(0xFFFF8A80),
    dangerContainer: Color(0xFF3A1614),
  );

  @override
  StatusColors copyWith() => this;

  @override
  StatusColors lerp(ThemeExtension<StatusColors>? other, double t) {
    if (other is! StatusColors) return this;
    return StatusColors(
      success: Color.lerp(success, other.success, t)!,
      successContainer:
          Color.lerp(successContainer, other.successContainer, t)!,
      onSuccessContainer:
          Color.lerp(onSuccessContainer, other.onSuccessContainer, t)!,
      warning: Color.lerp(warning, other.warning, t)!,
      warningContainer:
          Color.lerp(warningContainer, other.warningContainer, t)!,
      danger: Color.lerp(danger, other.danger, t)!,
      dangerContainer: Color.lerp(dangerContainer, other.dangerContainer, t)!,
    );
  }
}

extension MemoraThemeContext on BuildContext {
  ColorScheme get colors => Theme.of(this).colorScheme;
  TextTheme get text => Theme.of(this).textTheme;
  StatusColors get status =>
      Theme.of(this).extension<StatusColors>() ?? StatusColors.light;
}

// =============================================================
// THEME
// =============================================================

ThemeData memoraTheme({String? fontFamily = kFontFamily}) =>
    _buildTheme(Brightness.light, fontFamily);

ThemeData memoraDarkTheme({String? fontFamily = kFontFamily}) =>
    _buildTheme(Brightness.dark, fontFamily);

ThemeData _buildTheme(Brightness brightness, String? fontFamily) {
  final bool dark = brightness == Brightness.dark;

  final scheme = dark
      ? const ColorScheme.dark(
          primary: _tealDark,
          onPrimary: _onTealDark,
          primaryContainer: _tealContainerDark,
          onPrimaryContainer: _onTealContainerDark,
          secondary: _yellow,
          onSecondary: _ink,
          secondaryContainer: Color(0xFF3A3317),
          onSecondaryContainer: Color(0xFFFFF1BF),
          surface: _surfaceDark,
          onSurface: _onSurfaceDark,
          onSurfaceVariant: _mutedDark,
          surfaceContainerLowest: Color(0xFF0A1211),
          surfaceContainerLow: _cardDark,
          surfaceContainer: _cardDark,
          surfaceContainerHigh: Color(0xFF1E2C2B),
          surfaceContainerHighest: Color(0xFF253534),
          outline: _outlineDark,
          outlineVariant: _outlineVariantDark,
          error: _errorDark,
          onError: Color(0xFF3B0907),
        )
      : const ColorScheme.light(
          primary: _teal,
          onPrimary: Colors.white,
          primaryContainer: _tealContainer,
          onPrimaryContainer: _onTealContainer,
          secondary: _yellow,
          onSecondary: _ink,
          secondaryContainer: Color(0xFFFFF4CC),
          onSecondaryContainer: Color(0xFF3D3200),
          surface: _background,
          onSurface: _onSurface,
          onSurfaceVariant: _muted,
          surfaceContainerLowest: Colors.white,
          surfaceContainerLow: Colors.white,
          surfaceContainer: Colors.white,
          surfaceContainerHigh: Color(0xFFEAF4F2),
          surfaceContainerHighest: Color(0xFFE1EEEC),
          outline: _outline,
          outlineVariant: _outlineVariant,
          error: _error,
          onError: Colors.white,
        );

  final base = dark
      ? ThemeData.dark(useMaterial3: true)
      : ThemeData.light(useMaterial3: true);

  // Large, readable type scale (body 18, line height 1.5)
  final textTheme = base.textTheme
      .copyWith(
        displaySmall: const TextStyle(
            fontSize: 32, fontWeight: FontWeight.w700, height: 1.2),
        headlineMedium: const TextStyle(
            fontSize: 28, fontWeight: FontWeight.w700, height: 1.25),
        headlineSmall: const TextStyle(
            fontSize: 24, fontWeight: FontWeight.w700, height: 1.3),
        titleLarge: const TextStyle(
            fontSize: 22, fontWeight: FontWeight.w700, height: 1.3),
        titleMedium: const TextStyle(
            fontSize: 18, fontWeight: FontWeight.w600, height: 1.4),
        titleSmall: const TextStyle(
            fontSize: 16, fontWeight: FontWeight.w600, height: 1.4),
        bodyLarge: const TextStyle(fontSize: 18, height: 1.5),
        bodyMedium: const TextStyle(fontSize: 16, height: 1.5),
        bodySmall: const TextStyle(fontSize: 14, height: 1.45),
        labelLarge: const TextStyle(
            fontSize: 17, fontWeight: FontWeight.w600, height: 1.2),
        labelMedium: const TextStyle(
            fontSize: 14, fontWeight: FontWeight.w600, height: 1.2),
      )
      .apply(
        fontFamily: fontFamily,
        bodyColor: scheme.onSurface,
        displayColor: scheme.onSurface,
      );

  final buttonShape = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(Radii.md),
  );

  const buttonMinSize = Size(Space.touch, Space.touchLarge);

  return base.copyWith(
    colorScheme: scheme,
    textTheme: textTheme,
    scaffoldBackgroundColor: scheme.surface,
    canvasColor: scheme.surface,
    extensions: [dark ? StatusColors.dark : StatusColors.light],
    visualDensity: VisualDensity.standard,
    materialTapTargetSize: MaterialTapTargetSize.padded,

    appBarTheme: AppBarTheme(
      backgroundColor: scheme.surface,
      foregroundColor: scheme.onSurface,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 1,
      centerTitle: true,
      titleTextStyle: textTheme.titleLarge,
    ),

    cardTheme: CardThemeData(
      color: scheme.surfaceContainer,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(Radii.lg),
        side: BorderSide(color: scheme.outlineVariant, width: 1.5),
      ),
    ),

    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: scheme.primary,
        foregroundColor: scheme.onPrimary,
        disabledBackgroundColor: scheme.onSurface.withValues(alpha: 0.12),
        disabledForegroundColor: scheme.onSurface.withValues(alpha: 0.38),
        minimumSize: buttonMinSize,
        padding: const EdgeInsets.symmetric(horizontal: Space.lg),
        textStyle: textTheme.labelLarge,
        elevation: 0,
        shape: buttonShape,
      ),
    ),

    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: buttonMinSize,
        padding: const EdgeInsets.symmetric(horizontal: Space.lg),
        textStyle: textTheme.labelLarge,
        shape: buttonShape,
      ),
    ),

    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: scheme.primary,
        minimumSize: buttonMinSize,
        padding: const EdgeInsets.symmetric(horizontal: Space.lg),
        textStyle: textTheme.labelLarge,
        side: BorderSide(color: scheme.outline, width: 1.5),
        shape: buttonShape,
      ),
    ),

    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        foregroundColor: scheme.primary,
        minimumSize: const Size(Space.touch, Space.touch),
        textStyle: textTheme.labelLarge,
        shape: buttonShape,
      ),
    ),

    iconButtonTheme: IconButtonThemeData(
      style: IconButton.styleFrom(
        minimumSize: const Size(Space.touch, Space.touch),
      ),
    ),

    floatingActionButtonTheme: FloatingActionButtonThemeData(
      backgroundColor: scheme.secondary,
      foregroundColor: scheme.onSecondary,
      elevation: 2,
      extendedTextStyle: textTheme.labelLarge,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(Radii.md),
      ),
    ),

    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: scheme.surfaceContainer,
      contentPadding: const EdgeInsets.symmetric(
        horizontal: Space.md,
        vertical: 18,
      ),
      labelStyle: textTheme.bodyLarge?.copyWith(
        color: scheme.onSurfaceVariant,
      ),
      floatingLabelStyle: TextStyle(color: scheme.primary),
      hintStyle: textTheme.bodyLarge?.copyWith(
        color: scheme.onSurfaceVariant,
      ),
      helperStyle: textTheme.bodySmall?.copyWith(
        color: scheme.onSurfaceVariant,
      ),
      errorStyle: textTheme.bodySmall?.copyWith(color: scheme.error),
      prefixIconColor: scheme.onSurfaceVariant,
      suffixIconColor: scheme.onSurfaceVariant,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(Radii.md),
        borderSide: BorderSide(color: scheme.outline, width: 1.5),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(Radii.md),
        borderSide: BorderSide(color: scheme.outline, width: 1.5),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(Radii.md),
        borderSide: BorderSide(color: scheme.primary, width: 2.5),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(Radii.md),
        borderSide: BorderSide(color: scheme.error, width: 1.5),
      ),
      focusedErrorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(Radii.md),
        borderSide: BorderSide(color: scheme.error, width: 2.5),
      ),
    ),

    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: dark ? const Color(0xFFE3EFED) : _ink,
      contentTextStyle: textTheme.bodyMedium?.copyWith(
        color: dark ? _ink : Colors.white,
      ),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(Radii.sm),
      ),
    ),

    dialogTheme: DialogThemeData(
      backgroundColor: scheme.surfaceContainer,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(Radii.lg),
      ),
      titleTextStyle: textTheme.titleLarge,
      contentTextStyle: textTheme.bodyLarge,
    ),

    bottomSheetTheme: BottomSheetThemeData(
      backgroundColor: scheme.surfaceContainer,
      surfaceTintColor: Colors.transparent,
      showDragHandle: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(Radii.lg)),
      ),
    ),

    listTileTheme: ListTileThemeData(
      minVerticalPadding: 12,
      contentPadding: const EdgeInsets.symmetric(horizontal: Space.md),
      iconColor: scheme.onSurfaceVariant,
      titleTextStyle: textTheme.titleMedium,
      subtitleTextStyle: textTheme.bodyMedium?.copyWith(
        color: scheme.onSurfaceVariant,
      ),
    ),

    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected)
            ? scheme.onPrimary
            : scheme.outline,
      ),
      trackColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected)
            ? scheme.primary
            : scheme.surfaceContainerHighest,
      ),
      trackOutlineColor: WidgetStateProperty.all(scheme.outline),
    ),

    chipTheme: ChipThemeData(
      backgroundColor: scheme.surfaceContainer,
      side: BorderSide(color: scheme.outline),
      labelStyle: textTheme.bodyMedium,
      padding: const EdgeInsets.symmetric(horizontal: Space.sm, vertical: 10),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(Radii.lg),
      ),
    ),

    dividerTheme: DividerThemeData(
      color: scheme.outlineVariant,
      thickness: 1,
      space: Space.lg,
    ),

    progressIndicatorTheme: ProgressIndicatorThemeData(
      color: scheme.primary,
    ),
  );
}
