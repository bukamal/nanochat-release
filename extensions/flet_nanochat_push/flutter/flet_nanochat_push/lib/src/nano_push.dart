import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flet/flet.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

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
  final FlutterLocalNotificationsPlugin _local = FlutterLocalNotificationsPlugin();
  StreamSubscription<String>? _tokenSub;
  StreamSubscription<RemoteMessage>? _messageSub;
  StreamSubscription<RemoteMessage>? _openedSub;

  @override
  void initState() {
    super.initState();
    _init();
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
      const androidInit = AndroidInitializationSettings('@mipmap/ic_launcher');
      await _local.initialize(
        const InitializationSettings(android: androidInit),
        onDidReceiveNotificationResponse: (response) {
          if (response.payload != null && response.payload!.isNotEmpty) {
            _emitOpened(response.payload!);
          }
        },
      );
      const channel = AndroidNotificationChannel(
        'nanochat_messages',
        'رسائل NanoChat',
        description: 'إشعارات الرسائل والحالات الجديدة',
        importance: Importance.high,
      );
      await _local
          .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
          ?.createNotificationChannel(channel);
      final messaging = FirebaseMessaging.instance;
      await messaging.requestPermission(alert: true, badge: true, sound: true);
      final token = await messaging.getToken();
      if (token != null && token.isNotEmpty) _emitToken(token);
      _tokenSub = messaging.onTokenRefresh.listen(_emitToken);
      _messageSub = FirebaseMessaging.onMessage.listen((message) async {
        final notification = message.notification;
        if (notification != null) {
          final tag = message.data['tag']?.toString();
          await _local.show(
            notification.hashCode,
            notification.title ?? 'NanoChat',
            notification.body ?? 'لديك رسالة جديدة',
            NotificationDetails(
              android: AndroidNotificationDetails(
                'nanochat_messages',
                'رسائل NanoChat',
                channelDescription: 'إشعارات الرسائل والحالات الجديدة',
                importance: Importance.high,
                priority: Priority.high,
                tag: tag,
              ),
            ),
            payload: jsonEncode(message.data),
          );
        }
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
    _tokenSub?.cancel();
    _messageSub?.cancel();
    _openedSub?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => const SizedBox.shrink();
}
