package com.nano.nanochat.push

import android.os.Bundle
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricPrompt
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity

class BiometricActivity : FragmentActivity() {
    private var completed = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prompt = BiometricPrompt(
            this,
            ContextCompat.getMainExecutor(this),
            object : BiometricPrompt.AuthenticationCallback() {
                override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                    finishWith(true)
                }

                override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                    finishWith(false)
                }

                override fun onAuthenticationFailed() {
                    // Keep the prompt open so the user can retry.
                }
            },
        )
        val info = BiometricPrompt.PromptInfo.Builder()
            .setTitle("فتح NanoChat")
            .setSubtitle("أكّد هويتك للمتابعة")
            .setNegativeButtonText("استخدام رمز القفل")
            .setAllowedAuthenticators(BiometricManager.Authenticators.BIOMETRIC_WEAK)
            .setConfirmationRequired(false)
            .build()
        prompt.authenticate(info)
    }

    private fun finishWith(success: Boolean) {
        if (completed) return
        completed = true
        FletNanochatPushPlugin.completeBiometric(success)
        finish()
    }

    override fun onDestroy() {
        if (!completed) {
            completed = true
            FletNanochatPushPlugin.completeBiometric(false)
        }
        super.onDestroy()
    }
}
