import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';

import 'api_service.dart';

/// The spoken audio of the recall cards ("Where did you go next?").
///
/// Each card's audio is made once on the server and downloaded once by
/// the app: after that it plays from the phone's storage, instantly and
/// even offline. Files are named by the card's audio_id (a hash of its
/// words + the voice), so changed wording simply gets a new file. At most
/// [maxFiles] are kept; the oldest are deleted.
class CardAudio {
  CardAudio._();

  static const int maxFiles = 100;

  static final Map<String, Uint8List> _memory = {};
  static final Map<String, Future<Uint8List?>> _loading = {};
  static final RegExp _validId = RegExp(r'^[0-9a-f]{16}$');

  /// The card's audio, or null if it isn't available (server can't be
  /// reached, or the audio couldn't be made).
  static Future<Uint8List?> load(String? audioId) {
    if (audioId == null || !_validId.hasMatch(audioId)) {
      return Future.value(null);
    }

    final cached = _memory[audioId];
    if (cached != null) return Future.value(cached);

    // Asked twice at once (prefetch + swipe): share one download
    return _loading.putIfAbsent(audioId, () async {
      try {
        return await _load(audioId);
      } finally {
        _loading.remove(audioId);
      }
    });
  }

  /// Fetch several cards' audio in the background, one after another, so
  /// it is ready before the user swipes to them.
  static Future<void> prefetch(Iterable<String?> audioIds) async {
    for (final id in audioIds) {
      await load(id);
    }
  }

  static Future<Directory> _dir() async {
    final base = await getApplicationSupportDirectory();
    final dir = Directory('${base.path}/card_audio');
    if (!await dir.exists()) await dir.create(recursive: true);
    return dir;
  }

  static Future<Uint8List?> _load(String audioId) async {
    try {
      final dir = await _dir();
      final file = File('${dir.path}/$audioId.mp3');

      if (await file.exists()) {
        final bytes = await file.readAsBytes();
        _memory[audioId] = bytes;
        // Mark as recently used so trimming keeps it
        file.setLastModified(DateTime.now()).ignore();
        return bytes;
      }

      final response = await ApiService.dio.get(
        '/api/card_audio/',
        queryParameters: {'id': audioId},
      );
      final data = response.data;

      if (data is! Map || data['audio'] == null) return null;

      final bytes = base64Decode(data['audio'].toString());

      await file.writeAsBytes(bytes, flush: true);
      _memory[audioId] = bytes;

      _trim(dir).ignore();

      return bytes;
    } catch (e) {
      debugPrint('Card audio $audioId unavailable: $e');
      return null;
    }
  }

  static Future<void> _trim(Directory dir) async {
    final files = await dir.list().where((e) => e is File).cast<File>().toList();
    if (files.length <= maxFiles) return;

    final dated = <(File, DateTime)>[];
    for (final f in files) {
      dated.add((f, await f.lastModified()));
    }
    dated.sort((a, b) => a.$2.compareTo(b.$2));

    for (final (file, _) in dated.take(files.length - maxFiles)) {
      try {
        await file.delete();
      } catch (_) {}
    }
  }
}
