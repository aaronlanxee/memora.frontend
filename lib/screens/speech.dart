import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:speech_to_text/speech_recognition_error.dart';
import 'package:speech_to_text/speech_recognition_result.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

import 'package:memora/base/result_card.dart';
import 'package:memora/base/voice_orb.dart';
import 'package:memora/services/greeting_audio.dart';
import 'package:memora/services/prompt_stream.dart';
import 'package:memora/theme.dart';

/// Hands-free voice assistant (Siri-style).
///
/// While this screen is open the microphone listens on its own. When the
/// user stops talking, the question is sent. From that moment the
/// microphone is OFF (so nothing said meanwhile is sent, and Memora can't
/// hear its own voice) until the answer has been shown and spoken; then
/// it listens again. Tapping the orb pauses / resumes listening, or skips
/// the spoken answer.
class SpeechScreen extends StatefulWidget {
  const SpeechScreen({
    super.key,
    this.autoStart = true,
  });

  /// Start listening as soon as the screen opens
  final bool autoStart;

  @override
  State<SpeechScreen> createState() => SpeechScreenState();
}

/// Conversation turn
enum _Phase {
  /// Asking for the microphone / starting the recogniser
  starting,

  /// Microphone on, waiting for the user to speak
  listening,

  /// Question sent; microphone off until the answer is done
  thinking,

  /// Playing the spoken answer; microphone off
  speaking,

  /// Paused by the user (or the app went to the background)
  paused,

  /// Speech recognition can't be used (no permission / not supported)
  unavailable,
}

class SpeechScreenState extends State<SpeechScreen>
    with WidgetsBindingObserver {
  // ---------------- timings ----------------
  /// Silence after the last recognised word before the question is sent
  static const _endOfSpeech = Duration(milliseconds: 1300);

  /// Gap before listening again after an answer (lets the speaker's
  /// echo die down so Memora doesn't hear itself)
  static const _afterAnswerGap = Duration(milliseconds: 700);

  /// Retry delay when the recogniser stops without hearing anything
  static const _retryGap = Duration(milliseconds: 400);

  final stt.SpeechToText _speech = stt.SpeechToText();
  final AudioPlayer _player = AudioPlayer();
  StreamSubscription<void>? _playerDone;

  _Phase _phase = _Phase.starting;

  /// Live transcript of what the user is saying now
  String _heard = '';

  /// The last question that was sent, and its answer
  String? _question;
  PromptResult? _answer;

  String? _problem;

  // Voice loudness 0..1 for the orb, with an adaptive range because
  // Android and iOS report very different dB values
  double _level = 0;
  double _levelMin = 0;
  double _levelMax = 1;

  bool _initialized = false;
  bool _submitting = false;
  bool _resumeOnForeground = false;

  /// The spoken answer (or the greeting) is playing right now
  bool _playing = false;

  /// The greeting has been played on this visit
  bool _greeted = false;

  Timer? _silenceTimer;
  Timer? _restartTimer;

  final ScrollController _scroll = ScrollController();

  bool get _micOff =>
      _phase == _Phase.thinking || _phase == _Phase.speaking;

  // ==========================================================
  // LIFECYCLE
  // ==========================================================

  @override
  void initState() {
    super.initState();

    WidgetsBinding.instance.addObserver(this);

    _playerDone = _player.onPlayerComplete.listen((_) {
      _playing = false;
      _answerFinished();
    });

    if (widget.autoStart) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _start());
    } else {
      _phase = _Phase.paused;
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _silenceTimer?.cancel();
    _restartTimer?.cancel();
    _playerDone?.cancel();
    _speech.cancel();
    _player.dispose();
    _scroll.dispose();
    super.dispose();
  }

  /// Stop the microphone while the app is in the background, and pick
  /// up again when it comes back.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.inactive) {
      if (_phase == _Phase.listening || _phase == _Phase.starting) {
        _resumeOnForeground = true;
        _stopMic();
        _setPhase(_Phase.paused);
      }
    } else if (state == AppLifecycleState.resumed && _resumeOnForeground) {
      _resumeOnForeground = false;
      _listen();
    }
  }

  void _setPhase(_Phase phase) {
    if (!mounted) return;
    setState(() => _phase = phase);
  }

  // ==========================================================
  // LISTENING LOOP
  // ==========================================================

  Future<void> _start() async {
    if (!mounted) return;

    _setPhase(_Phase.starting);

    try {
      _initialized = _initialized ||
          await _speech.initialize(
            onStatus: _onStatus,
            onError: _onError,
          );
    } catch (e) {
      debugPrint('Speech init failed: $e');
      _initialized = false;
    }

    if (!mounted) return;

    if (!_initialized) {
      setState(() {
        _phase = _Phase.unavailable;
        _problem = 'Memora needs the microphone to hear you. Please allow '
            'microphone access, then tap the orb.';
      });
      return;
    }

    // Say hello first (once per visit). The microphone stays off while
    // the greeting plays; when it ends, listening starts by itself.
    if (!_greeted) {
      _greeted = true;
      if (await _greet()) return;
    }

    _listen();
  }

  /// Play the saved greeting. Returns false if it can't be played (then
  /// listening simply starts straight away).
  Future<bool> _greet() async {
    final bytes = await GreetingAudio.load();

    // The user may have paused or left while it was loading
    if (bytes == null || !mounted || _phase != _Phase.starting) return false;

    try {
      _setPhase(_Phase.speaking);
      _playing = true;
      await _player.stop();
      await _player.play(BytesSource(bytes));
      return true;
    } catch (e) {
      debugPrint('Greeting playback failed: $e');
      _playing = false;
      return false;
    }
  }

  /// Turn the microphone on (only between answers)
  Future<void> _listen() async {
    _restartTimer?.cancel();

    if (!mounted || _micOff || _submitting) return;

    if (!_initialized) {
      await _start();
      return;
    }

    if (_speech.isListening) return;

    setState(() {
      _phase = _Phase.listening;
      _heard = '';
      _problem = null;
      _level = 0;
    });

    try {
      await _speech.listen(
        onResult: _onResult,
        onSoundLevelChange: _onSoundLevel,
        listenOptions: stt.SpeechListenOptions(
          partialResults: true,
          cancelOnError: false,
          listenMode: stt.ListenMode.dictation,
          listenFor: const Duration(seconds: 60),
          pauseFor: const Duration(seconds: 4),
        ),
      );
    } catch (e) {
      debugPrint('Listen failed: $e');
      _retryListening(const Duration(seconds: 1));
    }
  }

  void _retryListening([Duration delay = _retryGap]) {
    _restartTimer?.cancel();

    if (_phase != _Phase.listening) return;

    _restartTimer = Timer(delay, _listen);
  }

  void _stopMic() {
    _silenceTimer?.cancel();
    _restartTimer?.cancel();
    _speech.cancel();
  }

  void _onResult(SpeechRecognitionResult result) {
    // Anything heard while thinking / speaking is ignored
    if (!mounted || _phase != _Phase.listening) return;

    final words = result.recognizedWords.trim();

    setState(() => _heard = words);

    if (words.isEmpty) return;

    if (result.finalResult) {
      _submit();
      return;
    }

    // Send once the user has been quiet for a moment
    _silenceTimer?.cancel();
    _silenceTimer = Timer(_endOfSpeech, _submit);
  }

  void _onStatus(String status) {
    debugPrint('Speech status: $status');

    if (!mounted || _phase != _Phase.listening || _submitting) return;

    // The recogniser stops by itself after a while (Android especially).
    // Send what was said, or simply start listening again.
    if (status == stt.SpeechToText.doneStatus ||
        status == stt.SpeechToText.notListeningStatus) {
      if (_heard.isNotEmpty) {
        _submit();
      } else {
        _retryListening();
      }
    }
  }

  void _onError(SpeechRecognitionError error) {
    debugPrint('Speech error: ${error.errorMsg} (permanent: ${error.permanent})');

    if (!mounted) return;

    final msg = error.errorMsg.toLowerCase();

    if (msg.contains('permission')) {
      _stopMic();
      setState(() {
        _phase = _Phase.unavailable;
        _problem = 'Memora needs the microphone to hear you. Please allow '
            'microphone access, then tap the orb.';
      });
      return;
    }

    if (_phase != _Phase.listening || _submitting) return;

    // "no match" / "speech timeout" just mean nobody spoke
    if (_heard.isNotEmpty) {
      _submit();
    } else {
      _retryListening(
        msg.contains('busy')
            ? const Duration(seconds: 1)
            : _retryGap,
      );
    }
  }

  void _onSoundLevel(double level) {
    if (!mounted || _phase != _Phase.listening) return;

    // Adapt to the device's range, then normalise to 0..1
    _levelMin = math.min(_levelMin, level);
    _levelMax = math.max(_levelMax, level);

    final range = math.max(_levelMax - _levelMin, 1.0);

    setState(() => _level = ((level - _levelMin) / range).clamp(0.0, 1.0));
  }

  // ==========================================================
  // ASK + ANSWER
  // ==========================================================

  Future<void> _submit() async {
    if (_submitting || _phase != _Phase.listening) return;

    final query = _heard.trim();

    if (query.isEmpty) {
      _retryListening();
      return;
    }

    _submitting = true;

    // Microphone OFF until the answer is done
    _stopMic();

    final answer = PromptResult();

    setState(() {
      _phase = _Phase.thinking;
      _question = query;
      _answer = answer;
      _heard = '';
      _level = 0;
    });

    var audioStarted = false;

    try {
      debugPrint('Voice query: $query');

      await PromptService.send(
        query,
        answer,
        source: 'voice',
        onEvent: (event) {
          if (event['type'] == 'text') _scrollToAnswer();

          if (event['type'] == 'audio' && answer.hasAudio) {
            audioStarted = true;
            _playAnswer(answer.audioBase64!);
          }
        },
      );
    } on PromptException catch (e) {
      answer.fail(e.message);
    } on DioException catch (e) {
      answer.fail(
        e.response != null
            ? 'Server error ${e.response?.statusCode}.'
            : 'I can\'t reach Memora right now. Please check the connection.',
      );
    } catch (e) {
      answer.fail('Something went wrong: $e');
    } finally {
      _submitting = false;
    }

    // No spoken answer (none sent, or it failed): carry on after a pause.
    // The answer already finished playing before the stream ended: carry
    // on now. Otherwise the player's "complete" event carries on.
    if (!audioStarted) {
      _answerFinished(const Duration(milliseconds: 1500));
    } else if (!_playing) {
      _answerFinished();
    }
  }

  Future<void> _playAnswer(String base64Audio) async {
    try {
      var data = base64Audio.trim();
      if (data.startsWith('data:')) data = data.split(',').last;

      final Uint8List bytes = base64Decode(data);

      _setPhase(_Phase.speaking);

      _playing = true;
      await _player.stop();
      await _player.play(BytesSource(bytes));
    } catch (e) {
      debugPrint('Audio playback failed: $e');
      _playing = false;
      _answerFinished();
    }
  }

  /// A recall card is read aloud (the user swiped to it). The microphone
  /// is off while it plays, so the card isn't heard as a new question;
  /// listening starts again when it ends. If the user paused Memora, the
  /// card is read but the microphone stays off.
  Future<void> _playCardAudio(Uint8List bytes) async {
    final paused =
        _phase == _Phase.paused || _phase == _Phase.unavailable;

    try {
      if (!paused) {
        _stopMic();
        _setPhase(_Phase.speaking);
        _playing = true;
      }

      await _player.stop();
      await _player.play(BytesSource(bytes));
    } catch (e) {
      debugPrint('Card audio playback failed: $e');
      _playing = false;
      if (!paused) _answerFinished();
    }
  }

  /// The answer has been shown / spoken: listen again
  void _answerFinished([Duration gap = _afterAnswerGap]) {
    if (!mounted) return;

    if (_phase == _Phase.paused || _phase == _Phase.unavailable) return;

    // still waiting for the stream to finish
    if (_submitting) return;

    _setPhase(_Phase.listening);

    _restartTimer?.cancel();
    _restartTimer = Timer(gap, _listen);
  }

  void _scrollToAnswer() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      _scroll.animateTo(
        _scroll.position.maxScrollExtent,
        duration: MemoraMotion.of(context),
        curve: MemoraMotion.curve,
      );
    });
  }

  // ==========================================================
  // CONTROLS
  // ==========================================================

  /// Orb / main button: pause, resume, or skip the spoken answer
  void _onOrbTap() {
    switch (_phase) {
      case _Phase.listening:
      case _Phase.starting:
        _stopMic();
        setState(() {
          _phase = _Phase.paused;
          _heard = '';
        });
        break;
      case _Phase.speaking:
        _playing = false;
        _player.stop();
        _answerFinished(const Duration(milliseconds: 300));
        break;
      case _Phase.paused:
      case _Phase.unavailable:
        _initialized ? _listen() : _start();
        break;
      case _Phase.thinking:
        // Please wait for the answer
        break;
    }
  }

  /// Used by the nav bar (press and hold the Speak tab): make sure the
  /// microphone is listening.
  Future<void> startListening() async {
    if (_phase == _Phase.paused || _phase == _Phase.unavailable) {
      _initialized ? await _listen() : await _start();
    }
  }

  /// Used by the nav bar (release the Speak tab): send what was said.
  Future<void> stopListening() async {
    if (_phase == _Phase.listening && _heard.isNotEmpty) {
      await _submit();
    }
  }

  // ==========================================================
  // UI
  // ==========================================================

  VoiceOrbState get _orbState => switch (_phase) {
        _Phase.listening => VoiceOrbState.listening,
        _Phase.thinking => VoiceOrbState.thinking,
        _Phase.speaking => VoiceOrbState.speaking,
        _ => VoiceOrbState.idle,
      };

  String get _statusText => switch (_phase) {
        _Phase.starting => 'Starting the microphone...',
        _Phase.listening => _heard.isEmpty ? 'Listening...' : 'Listening',
        _Phase.thinking => 'Thinking...',
        _Phase.speaking => 'Speaking...',
        _Phase.paused => 'Paused',
        _Phase.unavailable => 'Microphone off',
      };

  String get _hintText => switch (_phase) {
        _Phase.starting => 'One moment.',
        _Phase.listening => 'Just talk. I\'ll answer when you stop.',
        _Phase.thinking => 'I\'m not listening until I answer.',
        _Phase.speaking => 'Tap the orb to skip.',
        _Phase.paused => 'Tap the orb to start listening.',
        _Phase.unavailable => _problem ?? 'Tap the orb to try again.',
      };

  (IconData, String)? get _action => switch (_phase) {
        _Phase.listening ||
        _Phase.starting =>
          (Icons.pause_rounded, 'Pause listening'),
        _Phase.speaking => (Icons.skip_next_rounded, 'Skip answer'),
        _Phase.paused => (Icons.mic_rounded, 'Start listening'),
        _Phase.unavailable => (Icons.refresh_rounded, 'Try again'),
        _Phase.thinking => null,
      };

  @override
  Widget build(BuildContext context) {
    // Immersive dark look (like Siri), whatever the app theme is
    return Theme(
      data: memoraDarkTheme(),
      child: Builder(builder: _buildContent),
    );
  }

  Widget _buildContent(BuildContext context) {
    final colors = context.colors;
    final hasAnswer = _answer != null;
    final action = _action;

    return Scaffold(
      backgroundColor: const Color(0xFF061211),
      body: DecoratedBox(
        decoration: const BoxDecoration(
          gradient: RadialGradient(
            center: Alignment(0, 0.6),
            radius: 1.2,
            colors: [Color(0xFF0F2F2C), Color(0xFF061211)],
          ),
        ),
        child: SafeArea(
          bottom: false,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // ---------------- header ----------------
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  Space.lg, Space.md, Space.lg, 0,
                ),
                child: Semantics(
                  header: true,
                  child: Text('Speak', style: context.text.headlineMedium),
                ),
              ),

              // ---------------- conversation ----------------
              Expanded(
                child: SingleChildScrollView(
                  controller: _scroll,
                  padding: const EdgeInsets.fromLTRB(
                    Space.md, Space.md, Space.md, Space.md,
                  ),
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 560),
                      child: hasAnswer
                          ? _conversation(context)
                          : _welcome(context),
                    ),
                  ),
                ),
              ),

              // ---------------- live transcript ----------------
              AnimatedSize(
                duration: MemoraMotion.of(context),
                curve: MemoraMotion.curve,
                child: _heard.isEmpty
                    ? const SizedBox(width: double.infinity)
                    : Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: Space.lg,
                          vertical: Space.sm,
                        ),
                        child: Semantics(
                          liveRegion: true,
                          label: 'You are saying: $_heard',
                          excludeSemantics: true,
                          child: Text(
                            _heard,
                            textAlign: TextAlign.center,
                            maxLines: 4,
                            overflow: TextOverflow.ellipsis,
                            style: context.text.headlineSmall,
                          ),
                        ),
                      ),
              ),

              // ---------------- orb ----------------
              Center(
                child: Semantics(
                  button: action != null,
                  label: action?.$2 ?? 'Memora is thinking',
                  excludeSemantics: true,
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: _onOrbTap,
                    child: AnimatedContainer(
                      duration: MemoraMotion.of(context),
                      curve: MemoraMotion.curve,
                      width: hasAnswer ? 150 : 210,
                      height: hasAnswer ? 150 : 210,
                      child: FittedBox(
                        child: VoiceOrb(
                          state: _orbState,
                          level: _level,
                          size: 210,
                        ),
                      ),
                    ),
                  ),
                ),
              ),

              // ---------------- status ----------------
              Semantics(
                liveRegion: true,
                child: Text(
                  _statusText,
                  textAlign: TextAlign.center,
                  style: context.text.titleLarge,
                ),
              ),
              const SizedBox(height: Space.xs),
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: Space.lg),
                child: Text(
                  _hintText,
                  textAlign: TextAlign.center,
                  style: context.text.bodyMedium?.copyWith(
                    color: colors.onSurfaceVariant,
                  ),
                ),
              ),

              // ---------------- button ----------------
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  Space.lg, Space.md, Space.lg, Space.md,
                ),
                child: Center(
                  child: action == null
                      ? const SizedBox(height: Space.touchLarge)
                      : OutlinedButton.icon(
                          onPressed: _onOrbTap,
                          icon: Icon(action.$1),
                          label: Text(action.$2),
                          style: OutlinedButton.styleFrom(
                            foregroundColor: colors.onSurface,
                            side: BorderSide(color: colors.outline),
                            shape: const StadiumBorder(),
                          ),
                        ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _welcome(BuildContext context) {
    final colors = context.colors;

    return Padding(
      padding: const EdgeInsets.only(top: Space.xl),
      child: Column(
        children: [
          Text(
            GreetingAudio.text,
            textAlign: TextAlign.center,
            style: context.text.headlineSmall,
          ),
          const SizedBox(height: Space.md),
          Text.rich(
            TextSpan(
              text: 'Try saying ',
              style: context.text.bodyLarge?.copyWith(
                color: colors.onSurfaceVariant,
              ),
              children: [
                TextSpan(
                  text: '"Where is my bag?"',
                  style: TextStyle(
                    color: colors.onSurface,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ],
            ),
            textAlign: TextAlign.center,
          ),
        ],
      ),
    );
  }

  Widget _conversation(BuildContext context) {
    final colors = context.colors;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        // What the user asked
        Semantics(
          label: 'You asked: $_question',
          excludeSemantics: true,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                'You asked',
                style: context.text.labelMedium?.copyWith(
                  color: colors.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: Space.xs),
              Text(
                '"$_question"',
                textAlign: TextAlign.right,
                style: context.text.titleLarge?.copyWith(
                  color: colors.onSurface.withValues(alpha: 0.85),
                  fontWeight: FontWeight.w500,
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: Space.md),

        // Memora's answer (image + banner for "find object"). Shown once
        // something arrives; until then the orb says "Thinking...".
        AnimatedBuilder(
          animation: _answer!,
          builder: (context, _) {
            final answer = _answer!;
            final hasSomething = answer.hasText ||
                answer.hasImage ||
                answer.hasCards ||
                answer.error != null;

            return hasSomething
                ? ResultCard(
                    result: answer,
                    showWaiting: false,
                    onPlayCardAudio: _playCardAudio,
                  )
                : const SizedBox.shrink();
          },
        ),
      ],
    );
  }
}
