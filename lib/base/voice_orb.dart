import 'dart:math' as math;

import 'package:flutter/material.dart';

/// What the voice assistant is doing; drives the orb's look.
enum VoiceOrbState {
  /// Not listening (paused, or the microphone isn't available)
  idle,

  /// Microphone on; the orb follows the voice level
  listening,

  /// Question sent, waiting for the answer
  thinking,

  /// Playing the spoken answer
  speaking,
}

/// Siri-style glowing orb: soft coloured blobs that swirl around a
/// bright core. It swells with the user's voice while listening, spins
/// faster while thinking and pulses while speaking. With "remove
/// animations" turned on in the phone settings it stays still.
class VoiceOrb extends StatefulWidget {
  const VoiceOrb({
    super.key,
    required this.state,
    this.level = 0,
    this.size = 220,
  });

  final VoiceOrbState state;

  /// Voice loudness 0..1 (only used while listening)
  final double level;

  final double size;

  @override
  State<VoiceOrb> createState() => _VoiceOrbState();
}

class _VoiceOrbState extends State<VoiceOrb>
    with SingleTickerProviderStateMixin {
  late final AnimationController _clock;

  // Smoothed loudness, so the orb doesn't flicker
  double _level = 0;

  @override
  void initState() {
    super.initState();
    _clock = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 12),
    )..addListener(_tick);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();

    final reduceMotion = MediaQuery.maybeDisableAnimationsOf(context) == true;

    if (reduceMotion) {
      _clock.stop();
    } else if (!_clock.isAnimating) {
      _clock.repeat();
    }
  }

  void _tick() {
    final target = widget.state == VoiceOrbState.listening
        ? widget.level.clamp(0.0, 1.0)
        : 0.0;

    // rise quickly, fall slowly (like a VU meter)
    final speed = target > _level ? 0.35 : 0.08;
    _level += (target - _level) * speed;
  }

  @override
  void dispose() {
    _clock.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return RepaintBoundary(
      child: AnimatedBuilder(
        animation: _clock,
        builder: (context, _) {
          return CustomPaint(
            size: Size.square(widget.size),
            painter: _OrbPainter(
              time: _clock.value * 12, // seconds
              state: widget.state,
              level: _level,
            ),
          );
        },
      ),
    );
  }
}

class _OrbPainter extends CustomPainter {
  _OrbPainter({
    required this.time,
    required this.state,
    required this.level,
  });

  final double time;
  final VoiceOrbState state;
  final double level;

  // Memora palette: teal, mint, cyan, warm yellow
  static const _teal = Color(0xFF14B8A6);
  static const _mint = Color(0xFF5ED3C7);
  static const _cyan = Color(0xFF38BDF8);
  static const _yellow = Color(0xFFF9DF77);
  static const _blue = Color(0xFF6D8BFF);

  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    final base = size.shortestSide / 2;

    final bool idle = state == VoiceOrbState.idle;

    // How "alive" the orb is in each state
    final double speed = switch (state) {
      VoiceOrbState.idle => 0.15,
      VoiceOrbState.listening => 0.6,
      VoiceOrbState.thinking => 1.8,
      VoiceOrbState.speaking => 0.9,
    };

    final double pulse = switch (state) {
      VoiceOrbState.speaking =>
        0.10 * (0.5 + 0.5 * math.sin(time * 7)) +
            0.05 * (0.5 + 0.5 * math.sin(time * 11.3)),
      VoiceOrbState.listening => 0.03 * math.sin(time * 2) + level * 0.22,
      VoiceOrbState.thinking => 0.04 * math.sin(time * 4),
      VoiceOrbState.idle => 0.02 * math.sin(time * 1.2),
    };

    final double radius = base * (0.56 + pulse);
    final double opacity = idle ? 0.45 : 1.0;

    // ---- outer glow ----
    canvas.drawCircle(
      center,
      base,
      Paint()
        ..shader = RadialGradient(
          colors: [
            _mint.withValues(alpha: 0.35 * opacity),
            _teal.withValues(alpha: 0.10 * opacity),
            Colors.transparent,
          ],
          stops: const [0.0, 0.55, 1.0],
        ).createShader(Rect.fromCircle(center: center, radius: base)),
    );

    // ---- swirling blobs ----
    final blobs = [
      (_cyan, 0.0, 1.0, 0.30),
      (_yellow, 2.1, -1.3, 0.26),
      (_blue, 4.2, 0.8, 0.28),
      (_mint, 1.0, -0.6, 0.32),
    ];

    for (final (color, phase, direction, offsetFactor) in blobs) {
      final angle = phase + time * speed * direction;
      final wobble = 1 + 0.12 * math.sin(time * 1.7 + phase * 3);
      final offset = Offset(math.cos(angle), math.sin(angle)) *
          (radius * offsetFactor * wobble);
      final blobRadius = radius * (0.78 + 0.1 * math.sin(time * 2.3 + phase));
      final blobCenter = center + offset;

      canvas.drawCircle(
        blobCenter,
        blobRadius,
        Paint()
          ..blendMode = BlendMode.plus
          ..shader = RadialGradient(
            colors: [
              color.withValues(alpha: 0.85 * opacity),
              color.withValues(alpha: 0.0),
            ],
          ).createShader(
            Rect.fromCircle(center: blobCenter, radius: blobRadius),
          ),
      );
    }

    // ---- bright core ----
    canvas.drawCircle(
      center,
      radius * 0.62,
      Paint()
        ..shader = RadialGradient(
          colors: [
            Colors.white.withValues(alpha: 0.9 * opacity),
            Colors.white.withValues(alpha: 0.0),
          ],
        ).createShader(Rect.fromCircle(center: center, radius: radius * 0.62)),
    );

    // ---- thinking: a spinning arc around the orb ----
    if (state == VoiceOrbState.thinking) {
      final arcRect = Rect.fromCircle(center: center, radius: radius * 1.18);
      canvas.drawArc(
        arcRect,
        time * 3.5,
        math.pi * 0.7,
        false,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 4
          ..strokeCap = StrokeCap.round
          ..shader = SweepGradient(
            colors: [_mint.withValues(alpha: 0.0), _yellow, _mint],
            transform: GradientRotation(time * 3.5),
          ).createShader(arcRect),
      );
    }
  }

  @override
  bool shouldRepaint(_OrbPainter old) =>
      old.time != time || old.state != state || old.level != level;
}
