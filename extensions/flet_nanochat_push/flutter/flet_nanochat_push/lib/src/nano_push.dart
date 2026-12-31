import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:audioplayers/audioplayers.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flet/flet.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:record/record.dart' as rec;

import 'firebase_options.dart';

@pragma('vm:entry-point')
Future<void> nanoPushBackgroundHandler(RemoteMessage message) async {
  if (!Platform.isAndroid) return;
  await Firebase.initializeApp(options: firebaseOptions);
}

class NanoPushControl extends StatefulWidget {
  final Control? parent;
  final Control control;
  final FletControlBackend backend;

  const NanoPushControl({
    super.key,
    required this.parent,
    required this.control,
    required this.backend,
  });

  @override
  State<NanoPushControl> createState() => _NanoPushControlState();
}

class _NanoPushControlState extends State<NanoPushControl> {
  static const MethodChannel _updaterChannel =
      MethodChannel('com.nano.nanochat/updater');
  final rec.AudioRecorder _recorder = rec.AudioRecorder();
  final AudioPlayer _player = AudioPlayer();
  StreamSubscription<String>? _tokenSub;
  StreamSubscription<RemoteMessage>? _messageSub;
  StreamSubscription<RemoteMessage>? _openedSub;

  @override
  void initState() {
    super.initState();
    widget.control.onRemove.clear();
    widget.control.onRemove.add(_onRemove);
    widget.backend.subscribeMethods(widget.control.id, (methodName, args) async {
      if (methodName == "secure_get") {
        final name = args["name"]?.toString() ?? "";
        return await _updaterChannel.invokeMethod<String>(
          "secure_get",
          {"name": name},
        );
      }
      if (methodName == "secure_get_checked") {
        final name = args["name"]?.toString() ?? "";
        return await _updaterChannel.invokeMethod<String>(
          "secure_get_checked",
          {"name": name},
        ) ?? "error:bridge";
      }
      if (methodName == "secure_put") {
        final name = args["name"]?.toString() ?? "";
        final value = args["value"]?.toString() ?? "";
        final ok = await _updaterChannel.invokeMethod<bool>(
          "secure_put",
          {"name": name, "value": value},
        );
        return ok == true ? "ok" : "error";
      }
      if (methodName == "biometric_available") {
        final ok = await _updaterChannel.invokeMethod<bool>(
          "biometric_available",
        ) ?? false;
        return ok ? "true" : "false";
      }
      if (methodName == "biometric_authenticate") {
        final result = await _updaterChannel.invokeMethod<String>(
          "biometric_authenticate",
        );
        return result ?? "failed";
      }
      if (methodName == "install_apk") {
        final path = args["path"]?.toString() ?? "";
        final result = await _updaterChannel.invokeMethod<String>(
          "install_apk",
          {"path": path},
        );
        return result ?? "ok";
      }
      if (methodName == "start_recording") {
        final path = args["path"]?.toString() ?? "";
        if (path.isEmpty) return "false";
        if (!await _recorder.hasPermission()) return "denied";
        await _recorder.start(
          const rec.RecordConfig(
            encoder: rec.AudioEncoder.aacLc,
            bitRate: 64000,
            sampleRate: 44100,
          ),
          path: path,
        );
        return "true";
      }
      if (methodName == "stop_recording") {
        final path = await _recorder.stop();
        return path ?? "";
      }
      if (methodName == "cancel_recording") {
        await _recorder.cancel();
        return "ok";
      }
      if (methodName == "play_audio") {
        final path = args["path"]?.toString() ?? "";
        if (path.isEmpty) return "error";
        await _player.stop();
        await _player.play(DeviceFileSource(path));
        return "ok";
      }
      if (methodName == "stop_audio") {
        await _player.stop();
        return "ok";
      }
      return null;
    });
    _init();
  }

  void _onRemove() {
    widget.backend.unsubscribeMethods(widget.control.id);
  }

  void _emitToken(String token) {
    widget.backend.triggerControlEvent(widget.control.id, "token", token);
  }

  void _emitOpened(String payload) {
    widget.backend.triggerControlEvent(widget.control.id, "opened", payload);
  }

  Future<void> _init() async {
    if (!Platform.isAndroid) return;
    try {
      await Firebase.initializeApp(options: firebaseOptions);
      FirebaseMessaging.onBackgroundMessage(nanoPushBackgroundHandler);
      final messaging = FirebaseMessaging.instance;
      await messaging.requestPermission(alert: true, badge: true, sound: true);
      final token = await messaging.getToken();
      if (token != null && token.isNotEmpty) _emitToken(token);
      _tokenSub = messaging.onTokenRefresh.listen(_emitToken);
      _messageSub = FirebaseMessaging.onMessage.listen((message) {
        widget.backend.triggerControlEvent(
            widget.control.id, "message", jsonEncode(message.data));
      });
      _openedSub = FirebaseMessaging.onMessageOpenedApp.listen((message) {
        _emitOpened(jsonEncode(message.data));
      });
      final initial = await messaging.getInitialMessage();
      if (initial != null) {
        _emitOpened(jsonEncode(initial.data));
      }
    } catch (error) {
      debugPrint('NanoPush init error: $error');
    }
  }

  @override
  void dispose() {
    _recorder.dispose();
    _player.dispose();
    _tokenSub?.cancel();
    _messageSub?.cancel();
    _openedSub?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => const SizedBox.shrink();
}
