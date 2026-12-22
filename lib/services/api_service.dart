import 'package:dio/dio.dart';
import 'package:cookie_jar/cookie_jar.dart';
import 'package:dio_cookie_manager/dio_cookie_manager.dart';
import 'package:path_provider/path_provider.dart';

class ApiService {
  // ==========================================================
  // DIO CONFIGURATION
  // ==========================================================

  static final Dio dio = Dio(






    BaseOptions(
      // baseUrl: 'http://192.168.109.198:8000',
      baseUrl: 'http://192.168.108.167:8000',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
      },
      connectTimeout: const Duration(seconds: 30),
      receiveTimeout: const Duration(seconds: 120),
      responseType: ResponseType.json,
    ),
  );
 
  // ==========================================================
  // SESSION CONFIGURATION
  // ==========================================================

  static PersistCookieJar? cookieJar;
  static Future<void>? _setupFuture;

  static Future<void> setupSession() {
    return _setupFuture ??= _initializeSession();
  }

  static Future<void> _initializeSession() async {
    try {
      final directory = await getApplicationDocumentsDirectory();

      cookieJar = PersistCookieJar(
        storage: FileStorage('${directory.path}/cookies'),
      );

      dio.interceptors.add(
        CookieManager(cookieJar!),
      );

      print('COOKIE SESSION INITIALIZED');
    } catch (e) {
      print('COOKIE INITIALIZATION ERROR: $e');
      _setupFuture = null;
      rethrow;
    }
  }

  // ==========================================================
  // CHECK SESSION
  // ==========================================================

  static Future<bool> checkSession() async {
    try {
      await setupSession();

      final response = await dio.get(
        '/api/check-session/',
      );

      print('========== SESSION RESPONSE ==========');
      print('STATUS: ${response.statusCode}');
      print('DATA: ${response.data}');
      print('======================================');

      if (response.data is Map) {
        return response.data['logged_in'] == true;
      }

      return false;
    } on DioException catch (e) {
      print('========== SESSION HTTP ERROR ==========');
      print('STATUS: ${e.response?.statusCode}');
      print('DATA: ${e.response?.data}');
      print('MESSAGE: ${e.message}');
      print('========================================');

      return false;
    } catch (e) {
      print('SESSION ERROR: $e');
      return false;
    }
  }

  // ==========================================================
  // SEND USER QUERY TO DJANGO
  // ==========================================================

  static Future<Map<String, dynamic>> sendPrompt(
      String query,
      ) async {
    try {
      await setupSession();

      print('========== SENDING USER QUERY ==========');
      print('QUERY: $query');
      print('========================================');

      final response = await dio.post(
        '/api/user_prompt/',
        data: {
          'query': query,
        },
      );

      // ======================================================
      // CHECK HTTP RESPONSE
      // ======================================================

      print('========== RAW DJANGO RESPONSE ==========');
      print('STATUS: ${response.statusCode}');
      print('DATA TYPE: ${response.data.runtimeType}');
      print('DATA: ${response.data}');
      print('=========================================');

      // ======================================================
      // VALIDATE RESPONSE FORMAT
      // ======================================================

      if (response.data is! Map) {
        throw Exception(
          'Invalid Django response. Expected JSON object, '
              'received ${response.data.runtimeType}',
        );
      }

      final Map<String, dynamic> data =
      Map<String, dynamic>.from(response.data);

      // ======================================================
      // CHECK RESPONSE TEXT
      // ======================================================

      final String responseText =
          data['response']?.toString() ?? '';

      // ======================================================
      // CHECK AUDIO
      // ======================================================

      final dynamic rawAudio = data['audio'];

      String? audioBase64;

      if (rawAudio != null) {
        final value = rawAudio.toString().trim();

        if (value.isNotEmpty) {
          audioBase64 = value;
        }
      }

      final String? audioType =
      data['audio_type']?.toString();

      // ======================================================
      // DEBUG OUTPUT
      // ======================================================

      print('\n========== DJANGO RESPONSE DEBUG ==========');

      print('HTTP STATUS: ${response.statusCode}');

      print('RESPONSE TEXT: $responseText');

      print('AUDIO KEY EXISTS: ${data.containsKey('audio')}');

      print('AUDIO NULL: ${audioBase64 == null}');

      print('AUDIO TYPE: $audioType');

      print('AUDIO LENGTH: ${audioBase64?.length ?? 0}');

      print('AUDIO INCLUDED: ${audioBase64 != null}');

      print('IMAGE INCLUDED: ${data['image'] != null}');

      print('ALL RESPONSE KEYS: ${data.keys.toList()}');

      print('===========================================\n');

      // ======================================================
      // RETURN CLEAN RESPONSE
      // ======================================================

      return {
        ...data,
        'response': responseText,
        'audio': audioBase64,
        'audio_type': audioType,
      };
    }

    // ==========================================================
    // DIO ERROR
    // ==========================================================

    on DioException catch (e) {
      print('\n========== DIO ERROR ==========');

      print('STATUS: ${e.response?.statusCode}');

      print('RESPONSE DATA: ${e.response?.data}');

      print('REQUEST URL: ${e.requestOptions.uri}');

      print('REQUEST METHOD: ${e.requestOptions.method}');

      print('ERROR MESSAGE: ${e.message}');

      print('================================\n');

      rethrow;
    }

    // ==========================================================
    // GENERAL ERROR
    // ==========================================================

    catch (e, stackTrace) {
      print('========== SEND PROMPT ERROR ==========');
      print('ERROR: $e');
      print('STACK TRACE: $stackTrace');
      print('=======================================');

      rethrow;
    }
  }
}
