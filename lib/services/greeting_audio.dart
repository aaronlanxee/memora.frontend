import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';

import 'api_service.dart';

/// The spoken greeting of the voice assistant ("Hello! How can I help
/// you?"), in the same voice as Memora's answers.
///
/// It is generated only once on the server and downloaded only once by
/// the app: after that it is played from the phone's storage, instantly
/// and even offline. If the greeting text or voice changes on the server,
/// the new version is downloaded in the background and used next time.
class GreetingAudio {
  GreetingAudio._();

  /// Shown on screen while it is spoken (matches the server text)
  static const String text = "Hello, I'm Memora. How can I help you?";

  static const _fileName = 'greeting_audio';
  static const _versionFileName = 'greeting_audio.version';

  /// The words the saved audio says (to spot an outdated greeting)
  static const _textFileName = 'greeting_audio.text';

  static Uint8List? _memory;
  static bool _checkedThisRun = false;

  /// The greeting audio, or null if it isn't available yet (first time
  /// and the server can't be reached). Never waits longer than [timeout].
  static Future<Uint8List?> load({
    Duration timeout = const Duration(seconds: 6),
  }) async {
    if (_memory != null) {
      _refreshInBackground();
      return _memory;
    }

    try {
      final dir = await getApplicationSupportDirectory();
      final file = File('${dir.path}/$_fileName');

      final textFile = File('${dir.path}/$_textFileName');
      final savedText =
          await textFile.exists() ? await textFile.readAsString() : null;

      // Saved greeting says the CURRENT words: play it straight away
      if (await file.exists() && savedText == text) {
        _memory = await file.readAsBytes();
        _refreshInBackground();
        return _memory;
      }

      // First time, or the greeting's words changed: download it now.
      // If that fails (offline), an older saved greeting is still better
      // than none.
      try {
        final fresh = await _download(dir).timeout(timeout);
        if (fresh != null) return fresh;
      } catch (e) {
        debugPrint('Greeting download failed: $e');
      }

      if (await file.exists()) {
        _memory = await file.readAsBytes();
        return _memory;
      }

      return null;
    } catch (e) {
      debugPrint('Greeting audio unavailable: $e');
      return null;
    }
  }

  static Future<Uint8List?> _download(Directory dir) async {
    final response = await ApiService.dio.get('/api/greeting_audio/');
    final data = response.data;

    if (data is! Map || data['audio'] == null) return null;

    final bytes = base64Decode(data['audio'].toString());

    await File('${dir.path}/$_fileName').writeAsBytes(bytes, flush: true);
    await File('${dir.path}/$_versionFileName')
        .writeAsString(data['version']?.toString() ?? '');
    await File('${dir.path}/$_textFileName')
        .writeAsString(data['text']?.toString() ?? '');

    _memory = bytes;
    return bytes;
  }

  /// Once per app run: if the server's greeting changed, fetch the new
  /// one for next time. Cheap: asks only for the version first.
  static void _refreshInBackground() {
    if (_checkedThisRun) return;
    _checkedThisRun = true;

    () async {
      try {
        final dir = await getApplicationSupportDirectory();
        final versionFile = File('${dir.path}/$_versionFileName');
        final local =
            await versionFile.exists() ? await versionFile.readAsString() : '';

        final response = await ApiService.dio.get(
          '/api/greeting_audio/',
          queryParameters: {'check': 1},
        );
        final remote = response.data is Map
            ? response.data['version']?.toString()
            : null;

        if (remote != null && remote.isNotEmpty && remote != local) {
          await _download(dir);
          debugPrint('Greeting audio updated to version $remote');
        }
      } catch (e) {
        // Offline is fine: keep using the saved copy
        debugPrint('Greeting version check skipped: $e');
      }
    }();
  }
}
