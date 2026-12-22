
import 'dart:async';
import 'package:flutter/material.dart';
import 'package:avatar_glow/avatar_glow.dart';

import '../screens/speech.dart';
import '../screens/registered_objects.dart';
import '../screens/ask.dart';
import '../screens/reminders.dart';
import '../screens/caregiver_settings.dart';
import '../theme.dart';

class NavBar extends StatefulWidget {
  const NavBar({super.key});

  @override
  State<NavBar> createState() => _NavBarState();
}

class _NavBarState extends State<NavBar> {
  int _selectedIndex = 0;
  bool _isHoldingMic = false;
  bool _showMicEffect = false;

  Timer? _effectTimer;
  Timer? _listenTimer;

  final GlobalKey<SpeechScreenState> _speechKey =
  GlobalKey<SpeechScreenState>();

  late final List<Widget> _pages = [
    const RegisteredObjectsScreen(),
    const AskScreen(),
    SpeechScreen(key: _speechKey),
    const RemindersScreen(),
    const CaregiverSettingsScreen(),
  ];

  void _goToSpeech() {
    setState(() {
      _selectedIndex = 2;
      _isHoldingMic = false;
    });

    _triggerMicEffect();
  }

  void _holdToSpeak() {
    setState(() {
      _selectedIndex = 2;
      _isHoldingMic = true;
    });

    _triggerMicEffect();

    _listenTimer?.cancel();
    _listenTimer = Timer(
      const Duration(milliseconds: 100),
          () {
        if (mounted && _isHoldingMic) {
          _speechKey.currentState?.startListening();
        }
      },
    );
  }

  void _stopSpeaking() {
    _listenTimer?.cancel();
    _speechKey.currentState?.stopListening();

    if (mounted) {
      setState(() {
        _isHoldingMic = false;
      });
    }
  }

  void _triggerMicEffect() {
    _effectTimer?.cancel();

    setState(() {
      _showMicEffect = true;
    });

    _effectTimer = Timer(
      const Duration(milliseconds: 800),
          () {
        if (mounted) {
          setState(() {
            _showMicEffect = false;
          });
        }
      },
    );
  }

  // Navigation destinations: every tab has an icon AND a text label
  // (icon-only navigation is hard to understand, especially for older
  // users), an accessible name and a selected state.
  static const _destinations = [
    (Icons.inventory_2_outlined, Icons.inventory_2, 'My items'),
    (Icons.chat_bubble_outline, Icons.chat_bubble, 'Ask'),
    (Icons.mic_none_rounded, Icons.mic_rounded, 'Speak'),
    (Icons.notifications_none_rounded, Icons.notifications_rounded,
        'Reminders'),
    (Icons.settings_outlined, Icons.settings, 'Settings'),
  ];

  Widget _buildNavItem(int index) {
    final bool isSelected = _selectedIndex == index;
    final (icon, selectedIcon, label) = _destinations[index];
    final colors = Theme.of(context).colorScheme;
    final color = isSelected ? colors.primary : colors.onSurfaceVariant;

    return Semantics(
      button: true,
      selected: isSelected,
      label: label,
      excludeSemantics: true,
      child: InkWell(
        borderRadius: BorderRadius.circular(Radii.md),
        onTap: () {
          setState(() {
            _selectedIndex = index;
          });
        },
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 64),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              AnimatedContainer(
                duration: MemoraMotion.of(context, MemoraMotion.fast),
                curve: MemoraMotion.curve,
                width: 56,
                height: 32,
                decoration: BoxDecoration(
                  color: isSelected
                      ? colors.primaryContainer
                      : Colors.transparent,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Icon(
                  isSelected ? selectedIcon : icon,
                  size: 24,
                  color: isSelected ? colors.onPrimaryContainer : color,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: Theme.of(context).textTheme.labelMedium?.copyWith(
                  color: color,
                  fontWeight:
                      isSelected ? FontWeight.w700 : FontWeight.w600,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  // Microphone: the main action. Tap opens the Speak screen, which
  // starts listening by itself. Press and hold also works: releasing
  // sends what was said right away.
  Widget _buildMicItem() {
    final colors = Theme.of(context).colorScheme;
    final bool isSelected = _selectedIndex == 2;

    return Semantics(
      button: true,
      selected: isSelected,
      label: 'Speak',
      hint: 'Opens the voice assistant. It listens as soon as it opens',
      excludeSemantics: true,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: _goToSpeech,
        onLongPress: _holdToSpeak,
        onLongPressUp: _stopSpeaking,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 64),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              SizedBox(
                width: 64,
                height: 44,
                child: OverflowBox(
                  maxHeight: 80,
                  maxWidth: 80,
                  alignment: Alignment.bottomCenter,
                  child: _showMicEffect &&
                          MediaQuery.maybeDisableAnimationsOf(context) !=
                              true
                      ? AvatarGlow(
                          animate: true,
                          glowColor: colors.secondary,
                          glowRadiusFactor: 0.6,
                          duration: const Duration(milliseconds: 800),
                          child: _buildMicButton(),
                        )
                      : _buildMicButton(),
                ),
              ),
              const SizedBox(height: 4),
              Text(
                'Speak',
                style: Theme.of(context).textTheme.labelMedium?.copyWith(
                  color: isSelected
                      ? colors.primary
                      : colors.onSurfaceVariant,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildMicButton() {
    final colors = Theme.of(context).colorScheme;

    return Container(
      width: 60,
      height: 60,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: colors.secondary,
        border: Border.all(color: colors.surfaceContainer, width: 4),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.18),
            blurRadius: 10,
            offset: const Offset(0, 3),
          ),
        ],
      ),
      alignment: Alignment.center,
      child: Icon(
        _isHoldingMic ? Icons.mic_rounded : Icons.mic_none_rounded,
        size: 32,
        color: colors.onSecondary,
      ),
    );
  }

  @override
  void dispose() {
    _effectTimer?.cancel();
    _listenTimer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;

    return Scaffold(
      body: _pages[_selectedIndex],
      bottomNavigationBar: DecoratedBox(
        decoration: BoxDecoration(
          color: colors.surfaceContainer,
          border: Border(
            top: BorderSide(color: colors.outlineVariant, width: 1.5),
          ),
        ),
        child: SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: Space.xs,
              vertical: Space.xs,
            ),
            child: Row(
              children: [
                Expanded(child: _buildNavItem(0)),
                Expanded(child: _buildNavItem(1)),
                Expanded(child: _buildMicItem()),
                Expanded(child: _buildNavItem(3)),
                Expanded(child: _buildNavItem(4)),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
