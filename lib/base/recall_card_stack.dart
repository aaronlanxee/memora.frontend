import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/material.dart';

import '../services/card_audio.dart';
import '../services/prompt_stream.dart';
import '../theme.dart';

/// Plays a card's audio (the screen's own player, so it never talks over
/// another answer, and the Speak screen can turn the microphone off).
typedef CardAudioPlayer = Future<void> Function(Uint8List bytes);

/// Loads a card's audio by its id (CardAudio.load; replaceable in tests).
typedef CardAudioLoader = Future<Uint8List?> Function(String? audioId);

/// Guided-recall cards shown when the user still can't find an object.
///
/// The cards sit in a fanned stack, like a hand of playing cards. Swipe
/// the top card left (or tap Next) for the next question; swipe right
/// (or tap Back) to go back. The first cards show the last-seen picture.
class RecallCardStack extends StatefulWidget {
  const RecallCardStack({
    super.key,
    required this.cards,
    this.imageBase64,
    this.seenAtText,
    this.objectName,
    this.height = 540,
    this.onPlayAudio,
    this.audioLoader = CardAudio.load,
  });

  final List<RecallCard> cards;

  /// Plays a card's audio. Null: the stack uses its own player.
  /// The first card is NOT played on its own when the stack appears: the
  /// server's reply audio already reads it. Every card after that is read
  /// when it comes to the top, and the speaker button reads it again.
  final CardAudioPlayer? onPlayAudio;

  final CardAudioLoader audioLoader;

  /// Last-seen picture (base64 JPEG), or null if it was never seen
  final String? imageBase64;

  /// e.g. "December 02, 2026 at 03:42 PM"
  final String? seenAtText;

  final String? objectName;

  final double height;

  @override
  State<RecallCardStack> createState() => _RecallCardStackState();
}

class _RecallCardStackState extends State<RecallCardStack>
    with SingleTickerProviderStateMixin {
  /// A swipe further than this (px) or faster than [_flingSpeed] counts
  static const double _swipeDistance = 90;
  static const double _flingSpeed = 700;

  late final AnimationController _fly = AnimationController(vsync: this);
  Animation<double>? _flyAnimation;

  int _index = 0;

  /// How far the top card is dragged sideways
  double _dx = 0;

  double _width = 320;

  Uint8List? _image;

  /// Used only when the screen doesn't give its own player
  AudioPlayer? _ownPlayer;

  int get _count => widget.cards.length;
  bool get _isFirst => _index == 0;
  bool get _isLast => _index >= _count - 1;

  @override
  void initState() {
    super.initState();
    _decodeImage();
    _fly.addListener(() {
      final animation = _flyAnimation;
      if (animation != null) setState(() => _dx = animation.value);
    });
    _prefetchAudio();
  }

  // ==========================================================
  // CARD AUDIO
  // ==========================================================

  /// Download every card's audio now (saved on the phone), so swiping
  /// plays it at once.
  Future<void> _prefetchAudio() async {
    for (final card in widget.cards) {
      if (!mounted) return;
      await widget.audioLoader(card.audioId);
    }
  }

  /// Read the card on top aloud.
  Future<void> _speakCurrent() async {
    if (_count == 0) return;

    final index = _index;
    final bytes = await widget.audioLoader(widget.cards[index].audioId);

    // Swiped on while it was loading: don't read an old card
    if (bytes == null || !mounted || index != _index) return;

    try {
      final play = widget.onPlayAudio;

      if (play != null) {
        await play(bytes);
      } else {
        final player = _ownPlayer ??= AudioPlayer();
        await player.stop();
        await player.play(BytesSource(bytes));
      }
    } catch (e) {
      debugPrint('CARD AUDIO PLAYBACK ERROR: $e');
    }
  }

  @override
  void didUpdateWidget(RecallCardStack oldWidget) {
    super.didUpdateWidget(oldWidget);

    if (oldWidget.imageBase64 != widget.imageBase64) _decodeImage();

    if (oldWidget.cards != widget.cards) {
      _index = 0;
      _dx = 0;
    }
  }

  @override
  void dispose() {
    _fly.dispose();
    _ownPlayer?.dispose();
    super.dispose();
  }

  void _decodeImage() {
    final raw = widget.imageBase64;
    _image = null;

    if (raw == null || raw.trim().isEmpty) return;

    try {
      var data = raw.trim();
      if (data.startsWith('data:')) data = data.split(',').last;
      _image = base64Decode(data);
    } catch (e) {
      debugPrint('RECALL IMAGE DECODING ERROR: $e');
    }
  }

  // ==========================================================
  // MOVING BETWEEN CARDS
  // ==========================================================

  /// Slide the top card to [target] (px), then run [then].
  Future<void> _animateTo(double target, {VoidCallback? then}) async {
    _flyAnimation = Tween<double>(begin: _dx, end: target).animate(
      CurvedAnimation(parent: _fly, curve: MemoraMotion.curve),
    );
    _fly.duration = MemoraMotion.of(context);

    await _fly.forward(from: 0);

    if (!mounted) return;
    _flyAnimation = null;
    then?.call();
  }

  void _next() {
    if (_isLast || _fly.isAnimating) return;

    // The top card flies off to the left, the next one is underneath
    _animateTo(-_width * 1.3, then: () {
      setState(() {
        _index++;
        _dx = 0;
      });
      _speakCurrent();
    });
  }

  void _back() {
    if (_isFirst || _fly.isAnimating) return;

    setState(() {
      _index--;
      _dx = 0;
    });
    _speakCurrent();
  }

  void _restart() {
    if (_fly.isAnimating) return;
    setState(() {
      _index = 0;
      _dx = 0;
    });
    _speakCurrent();
  }

  void _onDragUpdate(DragUpdateDetails details) {
    if (_fly.isAnimating) return;
    setState(() => _dx += details.delta.dx);
  }

  void _onDragEnd(DragEndDetails details) {
    if (_fly.isAnimating) return;

    final speed = details.primaryVelocity ?? 0;

    if ((_dx < -_swipeDistance || speed < -_flingSpeed) && !_isLast) {
      _next();
    } else if ((_dx > _swipeDistance || speed > _flingSpeed) && !_isFirst) {
      _back();
    } else {
      // Not far enough: spring back
      _animateTo(0);
    }
  }

  // ==========================================================
  // UI
  // ==========================================================

  @override
  Widget build(BuildContext context) {
    if (_count == 0) return const SizedBox.shrink();

    final remaining = _count - _index;

    return LayoutBuilder(
      builder: (context, constraints) {
        _width = constraints.maxWidth.isFinite ? constraints.maxWidth : 320;

        return Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            SizedBox(
              height: widget.height,
              child: Stack(
                clipBehavior: Clip.none,
                children: [
                  // Fanned cards behind, like the icon: one tilted left,
                  // one tilted right. Fewer show near the end.
                  if (remaining > 2) _backCard(angle: -0.08, shift: -6),
                  if (remaining > 1) _backCard(angle: 0.08, shift: 6),

                  // Top card: follows the finger sideways. Inset so the
                  // fanned cards behind it peek out on both sides.
                  Positioned.fill(
                    left: _frontInset,
                    right: _frontInset,
                    child: Transform.translate(
                      offset: Offset(_dx, 0),
                      child: Transform.rotate(
                        angle: _dx / 900,
                        alignment: Alignment.bottomCenter,
                        child: GestureDetector(
                          behavior: HitTestBehavior.opaque,
                          onHorizontalDragUpdate: _onDragUpdate,
                          onHorizontalDragEnd: _onDragEnd,
                          child: _frontCard(widget.cards[_index]),
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),

            const SizedBox(height: Space.lg),
            _dots(),
            const SizedBox(height: Space.md),
            _buttons(),
          ],
        );
      },
    );
  }

  /// Side insets: the top card is narrower than the stack, and the
  /// tilted cards behind are narrower still, so their tilted corners
  /// stay on screen.
  static const double _frontInset = 18;
  static const double _backInset = 40;

  Widget _backCard({required double angle, required double shift}) {
    return Positioned.fill(
      left: _backInset,
      right: _backInset,
      top: Space.sm,
      child: ExcludeSemantics(
        child: Transform.translate(
          offset: Offset(shift, 6),
          child: Transform.rotate(
            angle: angle,
            alignment: Alignment.bottomCenter,
            child: DecoratedBox(
              decoration: BoxDecoration(
                color: context.colors.onSurface,
                borderRadius: BorderRadius.circular(Radii.lg),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _frontCard(RecallCard card) {
    final colors = context.colors;
    final showImage = card.showImage && _image != null;

    return Semantics(
      container: true,
      label: 'Card ${_index + 1} of $_count',
      hint: _isLast ? null : 'Swipe left for the next card',
      child: Material(
        color: colors.surface,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(Radii.lg),
          side: BorderSide(color: colors.onSurface, width: 3),
        ),
        elevation: 4,
        clipBehavior: Clip.antiAlias,
        // Fills the card height (question in the middle, swipe hint at
        // the bottom) but still scrolls if large text makes it too tall.
        child: LayoutBuilder(
          builder: (context, box) => SingleChildScrollView(
            padding: const EdgeInsets.all(_cardPadding),
            child: ConstrainedBox(
              constraints: BoxConstraints(
                minHeight: math.max(0, box.maxHeight - _cardPadding * 2),
              ),
              child: IntrinsicHeight(
                child: _cardContent(card, showImage),
              ),
            ),
          ),
        ),
      ),
    );
  }

  static const double _cardPadding = Space.md + 2;

  /// A picture for the text-only cards, so each question is easy to
  /// tell apart at a glance.
  static IconData _iconFor(String kind) {
    switch (kind) {
      case 'companion':
        return Icons.link_rounded;
      case 'context':
        return Icons.history_rounded;
      case 'after':
        return Icons.directions_walk_rounded;
      case 'doorway':
        return Icons.door_front_door_outlined;
      case 'busy':
        return Icons.front_hand_outlined;
      case 'habit':
        return Icons.home_outlined;
      case 'rest':
        return Icons.self_improvement_rounded;
      default:
        return Icons.lightbulb_outline_rounded;
    }
  }

  Widget _cardContent(RecallCard card, bool showImage) {
    final colors = context.colors;

    // Text-only cards: icon + question centred in the card
    final centred = !showImage;
    final align = centred ? TextAlign.center : TextAlign.start;

    return Column(
            crossAxisAlignment: centred
                ? CrossAxisAlignment.center
                : CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      'CARD ${_index + 1} OF $_count',
                      style: context.text.labelMedium?.copyWith(
                        color: colors.onSurfaceVariant,
                        letterSpacing: 0.6,
                      ),
                    ),
                  ),
                  // Hear this card again
                  IconButton.filledTonal(
                    onPressed: _speakCurrent,
                    tooltip: 'Read this card aloud',
                    icon: const Icon(Icons.volume_up_rounded),
                  ),
                ],
              ),

              const SizedBox(height: Space.sm + 4),

              if (centred) ...[
                const Spacer(),
                ExcludeSemantics(
                  child: Container(
                    width: 88,
                    height: 88,
                    decoration: BoxDecoration(
                      color: colors.primaryContainer,
                      shape: BoxShape.circle,
                    ),
                    child: Icon(
                      _iconFor(card.kind),
                      size: 44,
                      color: colors.onPrimaryContainer,
                    ),
                  ),
                ),
                const SizedBox(height: Space.lg),
              ],

              if (showImage) ...[
                ClipRRect(
                  borderRadius: BorderRadius.circular(Radii.sm),
                  child: AspectRatio(
                    aspectRatio: 4 / 3,
                    child: Image.memory(
                      _image!,
                      fit: BoxFit.cover,
                      gaplessPlayback: true,
                      semanticLabel: widget.objectName != null
                          ? 'Where your ${widget.objectName} was last seen'
                          : 'Where it was last seen',
                      errorBuilder: (context, error, stackTrace) =>
                          const SizedBox.shrink(),
                    ),
                  ),
                ),
                const SizedBox(height: Space.sm + 4),
                if (widget.seenAtText != null) ...[
                  _timeChip(widget.seenAtText!),
                  const SizedBox(height: Space.sm + 4),
                ],
              ],

              Text(
                card.question,
                textAlign: align,
                style: context.text.titleLarge?.copyWith(
                  fontWeight: FontWeight.w700,
                  height: 1.3,
                ),
              ),

              if (card.hint.isNotEmpty) ...[
                const SizedBox(height: Space.sm + 2),
                Text(
                  card.hint,
                  textAlign: align,
                  style: context.text.bodyLarge?.copyWith(
                    color: colors.onSurfaceVariant,
                    height: 1.45,
                  ),
                ),
              ],

              // Pushes the swipe hint / Start over to the bottom
              const Spacer(),
              const SizedBox(height: Space.lg),

              if (_isLast)
                SizedBox(
                  width: double.infinity,
                  height: Space.touch,
                  child: FilledButton.tonalIcon(
                    onPressed: _restart,
                    icon: const Icon(Icons.replay_rounded),
                    label: const Text('Start over'),
                  ),
                )
              else
                Center(
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.swipe_left_rounded,
                        size: 20,
                        color: colors.onSurfaceVariant,
                      ),
                      const SizedBox(width: Space.xs + 2),
                      Flexible(
                        child: Text(
                          'Swipe left for the next card',
                          style: context.text.bodyMedium?.copyWith(
                            color: colors.onSurfaceVariant,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
            ],
          );
  }

  Widget _timeChip(String text) {
    final status = context.status;

    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: Space.sm + 4,
        vertical: Space.xs + 2,
      ),
      decoration: BoxDecoration(
        color: status.dangerContainer,
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.history_rounded, size: 18, color: status.danger),
          const SizedBox(width: Space.xs + 2),
          Flexible(
            child: Text(
              'Last seen $text',
              style: context.text.labelLarge?.copyWith(color: status.danger),
            ),
          ),
        ],
      ),
    );
  }

  Widget _dots() {
    final colors = context.colors;

    return ExcludeSemantics(
      child: Wrap(
        spacing: 6,
        children: [
          for (var i = 0; i < _count; i++)
            AnimatedContainer(
              duration: MemoraMotion.of(context, MemoraMotion.fast),
              width: i == _index ? 18 : 8,
              height: 8,
              decoration: BoxDecoration(
                color: i == _index ? colors.primary : colors.outlineVariant,
                borderRadius: BorderRadius.circular(4),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buttons() {
    return Row(
      children: [
        Expanded(
          child: SizedBox(
            height: Space.touchLarge,
            child: OutlinedButton.icon(
              onPressed: _isFirst ? null : _back,
              icon: const Icon(Icons.arrow_back_rounded),
              label: const Text('Back'),
            ),
          ),
        ),
        const SizedBox(width: Space.sm + 4),
        Expanded(
          child: SizedBox(
            height: Space.touchLarge,
            child: FilledButton.icon(
              onPressed: _isLast ? null : _next,
              icon: const Icon(Icons.arrow_forward_rounded),
              label: const Text('Next'),
            ),
          ),
        ),
      ],
    );
  }
}

/// Height for the card stack on this screen: tall enough for the picture
/// and question, but leaves room for the buttons on small phones.
double recallStackHeight(BuildContext context) {
  final screen = MediaQuery.sizeOf(context).height;
  return math.max(420, math.min(560, screen * 0.62));
}
