# إعداد Supabase وCloudflare

## 1. Supabase

أنشئ مشروعاً مخصصاً لـNanoChat في حسابك. لا تستخدم مشروع تطبيق آخر أو بياناته. إنشاء الحسابات والخدمات الخارجية يتطلب وصولاً إلى حسابك.

1. افتح SQL Editor وشغّل ملفات `supabase/migrations/` بالترتيب على مشروع جديد مخصص (`202612230001_core.sql` ثم `202612270001_contacts_trips.sql` ثم `202612270002_account_passport.sql` ثم `202612270003_e2ee.sql` ثم `202612270004_admin_reports.sql` ثم `202612270005_receipts.sql` ثم `202612270006_realtime.sql` ثم `202612270007_typing.sql` ثم `202612270008_media.sql` ثم `202612270009_story_delete.sql` ثم `202612280001_push.sql` ثم `202612280002_story_replies.sql`). بديل ذلك ربط Supabase CLI ثم `supabase db push`. تنشئ migration الوسائط bucket `nanochat-media` خاصاً وسياساته تلقائياً.
2. فعّل Email Auth، وعدّل قالبي **Magic link or OTP** و**Confirm sign up** ليحتويا `{{ .Token }}` لإرسال رمز بدلاً من الاكتفاء برابط.
3. للإرسال خارج عناوين فريق المشروع وإطلاق حقيقي، اضبط SMTP خاصاً بك وراجع حدود البريد ومكافحة الإساءة. مزود البريد الافتراضي ليس حلاً عاماً للإنتاج.
4. انسخ Project URL والمفتاح Publishable أو anon إلى متغيرات بيئة العميل:

```bash
export NANOCHAT_SUPABASE_URL="https://YOUR_PROJECT.supabase.co"
export NANOCHAT_SUPABASE_KEY="YOUR_PUBLISHABLE_KEY"
nanochat
```

5. جرّب حسابين: فعّل السماح بالبحث في الملفين، ابحث بالـID، أرسل طلب تواصل واقبله، ثم تبادل الرسائل. اترك أحد الطرفين دون اتصال وتحقق من تسليم الرسائل بعد عودته.
   لتفعيل Realtime الخاص، فعّل Realtime في مشروع Supabase وأوقف خيار **Allow public access** في إعدادات Realtime حتى تُطبّق سياسة RLS على القنوات الخاصة. إن تعذر اتصال WebSocket يعود العميل تلقائياً إلى المزامنة التكيفية.
6. لفتح لوحة الإبلاغات لحساب مشرف، اضبط `app_metadata` من لوحة Supabase أو بمفتاح إداري على الخادم فقط:
   `update auth.users set raw_app_meta_data = raw_app_meta_data || '{"role":"admin"}'::jsonb where email = 'ADMIN_EMAIL';`
   لا تستخدم مفاتيح إدارية داخل التطبيق. أعد تشغيل الجلسة بعد التعديل ليحصل JWT على الصلاحية.

لا توضع مفاتيح `service_role` أو `sb_secret_...` في العميل أو المستودع. مفتاح anon القديم JWT ممكن تقنياً، لكن تأكد بنفسك أنه anon وليس service_role؛ يفضل المفتاح Publishable الحديث.

## 2. إشعارات FCM (Android)

1. أنشئ مشروع Firebase على خطة Spark المجانية وأضف تطبيق Android باسم الحزمة `com.nano.nanochat`.
2. نزّل `google-services.json` وفعّل **Firebase Cloud Messaging API**.
3. من Project Settings → Service accounts ولّد مفتاح JSON لحساب الخدمة.
4. `google-services.json` يُستخدم لتوليد إعدادات Firebase داخل امتداد Flutter، ومفتاح حساب الخدمة يُحفظ في أسرار Cloudflare فقط:
   - `FIREBASE_PROJECT_ID`
   - `FIREBASE_CLIENT_EMAIL`
   - `FIREBASE_PRIVATE_KEY`
5. انشر العامل؛ يعمل كل دقيقة على `notification_events` ويرسل FCM HTTP v1 إلى رموز الأجهزة المسجلة.
6. تحديثات التطبيق: سير عمل البناء في `nanochat-release` ينشئ إصدار GitHub بوسم `vX.Y.Z` وملف `NanoChat.apk`. يجب أن تكون الوسوم والإصدارات على نفس مفتاح توقيع Android حتى يسمح المثبّت بالتحديث فوق النسخة المثبتة.

## 3. Cloudflare

```bash
cd cloudflare
npm ci
npx wrangler login
npx wrangler secret put SUPABASE_URL
npx wrangler secret put SUPABASE_PUBLISHABLE_KEY
npx wrangler secret put SUPABASE_SERVICE_ROLE_KEY
npm run check
npm run deploy
```

اضبط `ALLOWED_ORIGIN` على نطاق واجهة الإدارة المستقبلي. استخدم المفتاح الإداري القديم `service_role` لهذا Worker فقط، لحين توحيد دعم المفاتيح الإدارية الحديثة. هذا العامل لا يمرر رسائل الدردشة؛ العميل يستخدم Supabase مباشرة، والعامل ينفذ التنظيف الدوري وفحص القدرات. الواجهة `GET /health` عامة؛ `GET /v1/capabilities` تتطلب Bearer access token صالحاً يتحقق منه Supabase.

الحقول الخاصة بمدة الوسائط في القدرات تصف السياسة المستهدفة؛ `media_upload=false` يعني أن رفع الملفات غير متاح بعد.

بدون نشر العامل أو جدولة بديلة، تمنع الاستعلامات قراءة المحتوى المنتهي لكن لن يُحذف مادياً تلقائياً. العامل المجدول يحذف ملفات الوسائط المنتهية من Storage عبر `expired_media` ثم يشغّل `cleanup_expired`. يمكن جدولة `select public.cleanup_expired();` بصلاحية إدارية عبر Supabase Cron كبديل جزئي، لكنه لا يحذف ملفات Storage. راقب فشل مهمة التنظيف وحدود الخطة.

## 4. Android

```bash
pip install 'flet[cli]==0.28.3'
flet build apk
```

البناء يحتاج Flutter وAndroid SDK ومتطلبات Flet 0.28.3.

### توقيع APK بمفتاح إصدار ثابت

كل بناء بلا توقيع ثابت يُوقّع بمفتاح debug مؤقت مختلف، فيرفض أندرويد التثبيت فوق النسخة القديمة («التطبيق ليس مثبتاً»). لذلك يحتفظ المستودع العام بأسرار التوقيع التالية:

- `ANDROID_KEYSTORE_BASE64`: نسخة base64 من ملف `nanochat-upload.jks`.
- `ANDROID_KEYSTORE_PASSWORD` و`ANDROID_KEY_PASSWORD`: كلمة مرور المخزن والمفتاح.
- `ANDROID_KEY_ALIAS`: اسم المفتاح داخل المخزن (`nanochat`).

خطوة البناء تفكّ المخزن مؤقتاً وتمرر `--android-signing-key-store` و`--android-signing-key-alias` و`--build-number` لـFlet. لا تُرفع ملفات المخزن أو كلمات المرور إلى أي مستودع؛ تُحفظ نسخة احتياطية آمنة منها خارج GitHub. فقدان المخزن يمنع إصدار تحديثات قابلة للتثبيت فوق النسخ السابقة، لذا يجب الاحتفاظ به.

إن ثبّت المستخدم سابقاً نسخة موقّعة بمفتاح debug مختلف، فيلزمه حذفها مرة واحدة ثم تثبيت النسخة الموقّعة الجديدة؛ وبعدها تعمل التحديثات فوق بعضها. إعداد متغيرات البيئة على جهاز البناء وحده لا يضمن تضمينها في APK؛ يجب إضافة مسار إعداد آمن للمفتاح العام أو ملف إعداد عام أثناء مرحلة تكامل الهاتف. لا تُضمّن أي مفتاح إداري. إشعارات الخلفية وOAuth ومخزن المفاتيح وGPS تحتاج تكاملات أصلية لاحقة.

## 5. المجانية

يمكن بدء تجربة صغيرة ضمن الخطط المجانية؛ لا تُفعّل خطة مدفوعة أو مورداً مدفوعاً تلقائياً. راجع حصص Supabase (التخزين والنقل وAuth وRealtime وسياسة الخمول) وCloudflare الحالية قبل النشر. لا حاجة إلى D1 أو Durable Objects أو R2 في هذا الإصدار لأن البيانات في Supabase والوسائط غير مفعلة. عند إضافة R2 تحقق من متطلبات البطاقة وحدود العمليات. تجنب تكرار البيانات بين خدمتين دون حاجة.
