package com.nano.nanochat.push

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.biometric.BiometricManager
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.embedding.engine.plugins.activity.ActivityAware
import io.flutter.embedding.engine.plugins.activity.ActivityPluginBinding
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class FletNanochatPushPlugin : FlutterPlugin, MethodChannel.MethodCallHandler, ActivityAware {
    private lateinit var channel: MethodChannel
    private lateinit var context: Context
    private var activity: Activity? = null

    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        context = binding.applicationContext
        channel = MethodChannel(binding.binaryMessenger, "com.nano.nanochat/updater")
        channel.setMethodCallHandler(this)
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        channel.setMethodCallHandler(null)
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "install_apk" -> NanoChatUpdateInstaller.install(
                context,
                call.argument<String>("path").orEmpty(),
                result,
            )
            "secure_put" -> securePut(
                call.argument<String>("name").orEmpty(),
                call.argument<String>("value").orEmpty(),
                result,
            )
            "secure_get" -> result.success(secureGet(call.argument<String>("name").orEmpty()))
            "secure_get_checked" -> result.success(secureGetChecked(call.argument<String>("name").orEmpty()))
            "biometric_available" -> result.success(biometricAvailable())
            "biometric_authenticate" -> authenticateBiometric(result)
            else -> result.notImplemented()
        }
    }

    private fun biometricAvailable(): Boolean {
        return BiometricManager.from(context)
            .canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_WEAK) ==
            BiometricManager.BIOMETRIC_SUCCESS
    }

    private fun authenticateBiometric(result: MethodChannel.Result) {
        val current = activity
        if (current == null) {
            result.success("unavailable")
            return
        }
        if (biometricResult != null) {
            result.error("busy", "biometric prompt already active", null)
            return
        }
        if (!biometricAvailable()) {
            result.success("unavailable")
            return
        }
        biometricResult = result
        current.startActivity(Intent(current, BiometricActivity::class.java))
    }

    override fun onAttachedToActivity(binding: ActivityPluginBinding) {
        activity = binding.activity
    }

    override fun onDetachedFromActivityForConfigChanges() {
        activity = null
    }

    override fun onReattachedToActivityForConfigChanges(binding: ActivityPluginBinding) {
        activity = binding.activity
    }

    override fun onDetachedFromActivity() {
        activity = null
        completeBiometric(false)
    }

    private val prefs by lazy {
        context.getSharedPreferences("nanochat_secure", Context.MODE_PRIVATE)
    }

    private fun secretKey(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    private fun securePut(name: String, value: String, result: MethodChannel.Result) {
        if (name.isBlank() || value.isEmpty()) {
            result.error("invalid", "empty name/value", null)
            return
        }
        try {
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, secretKey())
            val encrypted = cipher.iv + cipher.doFinal(value.toByteArray(Charsets.UTF_8))
            prefs.edit().putString(name, Base64.encodeToString(encrypted, Base64.NO_WRAP)).apply()
            result.success(true)
        } catch (error: Exception) {
            result.error("keystore", error.message, null)
        }
    }

    private fun secureGetChecked(name: String): String {
        if (name.isBlank()) return "error:empty name"
        if (!prefs.contains(name)) return "missing"
        return try {
            val encoded = prefs.getString(name, null) ?: return "missing"
            val raw = Base64.decode(encoded, Base64.NO_WRAP)
            if (raw.size < 29) return "error:corrupt"
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, raw.copyOfRange(0, 12)))
            "ok:" + String(cipher.doFinal(raw.copyOfRange(12, raw.size)), Charsets.UTF_8)
        } catch (error: Exception) {
            "error:" + (error.message ?: "keystore")
        }
    }

    private fun secureGet(name: String): String? {
        if (name.isBlank()) return null
        val encoded = prefs.getString(name, null) ?: return null
        return try {
            val raw = Base64.decode(encoded, Base64.NO_WRAP)
            if (raw.size < 29) return null
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, secretKey(), GCMParameterSpec(128, raw.copyOfRange(0, 12)))
            String(cipher.doFinal(raw.copyOfRange(12, raw.size)), Charsets.UTF_8)
        } catch (_: Exception) {
            null
        }
    }

    companion object {
        private const val KEY_ALIAS = "nanochat_master_v1"

        @Volatile
        private var biometricResult: MethodChannel.Result? = null

        fun completeBiometric(success: Boolean) {
            val pending = biometricResult ?: return
            biometricResult = null
            pending.success(if (success) "ok" else "failed")
        }
    }
}
