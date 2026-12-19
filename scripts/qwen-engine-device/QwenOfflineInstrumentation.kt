package ru.dalveter.qwenprobe

import android.app.Activity
import android.app.Instrumentation
import android.content.Context
import android.content.pm.ApplicationInfo
import android.net.ConnectivityManager
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import kotlinx.coroutines.runBlocking
import ru.dikora.app.data.ai.AiModelManager
import ru.dikora.app.data.ai.AiModelRegistry
import ru.dikora.app.data.ai.LocalLlmProvider
import ru.dikora.app.data.ai.LlamaCppRuntime
import java.util.Locale

/** Disposable debug-only test. Uses the identical native provider as the app without reading its stores. */
class QwenOfflineInstrumentation : Instrumentation() {
    override fun onCreate(arguments: Bundle?) {
        super.onCreate(arguments)
        start()
    }

    override fun onStart() {
        var stage = "isolated_target"
        val receipt = Bundle()
        val started = SystemClock.elapsedRealtime()
        try {
            val ctx = targetContext
            check(ctx.packageName == "ru.dikora.app.weatherpilot")
            check(context.packageName == "ru.dikora.app.weatherpilot.test")
            check(ctx.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0)
            check(Build.VERSION.SDK_INT == 35 && Build.SUPPORTED_ABIS.firstOrNull() == "x86_64")
            stage = "offline"
            checkOffline(ctx)
            stage = "pinned_model_integrity"
            val metadata = AiModelRegistry.QWEN_2_5_0_5B
            check(metadata.sha256Checksum == EXPECTED_SHA && metadata.downloadSizeBytes == 491_400_032L)
            val manager = AiModelManager(ctx)
            check(manager.verifyIntegrity(metadata))

            stage = "jni_initialization"
            check(LlamaCppRuntime.isRuntimeAvailable() && LlamaCppRuntime.initializeBackend())
            stage = "production_readiness"
            val provider = LocalLlmProvider(manager)
            provider.checkReadiness().getOrThrow()

            stage = "generation"
            checkOffline(ctx)
            val inferenceStart = SystemClock.elapsedRealtime()
            val answer = runBlocking {
                provider.answer(
                    prompt = "Объясни по-русски разницу между спиннингом и поплавочной удочкой",
                    context = "",
                ).getOrThrow()
            }
            val inferenceMs = SystemClock.elapsedRealtime() - inferenceStart
            checkOffline(ctx)
            stage = "russian_output"
            val text = answer.trim().lowercase(Locale.ROOT)
            val tokens = Regex("[а-яё]+").findAll(text).map { it.value }.toList()
            check(tokens.size >= 8 && tokens.toSet().size >= 6)
            check(tokens.any { it.startsWith("спиннинг") })
            check(tokens.any { it.startsWith("поплав") || it.startsWith("удоч") })
            receipt.putString("result", "PASS_NATIVE_OFFLINE_GENERATION")
            receipt.putString("provider", "LocalLlmProvider/llama.cpp")
            receipt.putString("model_sha256", EXPECTED_SHA)
            receipt.putLong("inference_ms", inferenceMs)
            receipt.putInt("russian_word_count", tokens.size)
            receipt.putLong("elapsed_ms", SystemClock.elapsedRealtime() - started)
            finish(Activity.RESULT_OK, receipt)
        } catch (_: Exception) {
            fail(receipt, stage, started)
        } catch (_: LinkageError) {
            fail(receipt, stage, started)
        }
    }

    private fun fail(receipt: Bundle, stage: String, started: Long) {
        receipt.putString("result", "FAIL_NATIVE_OFFLINE_DIAGNOSTIC")
        receipt.putString("stage", stage)
        receipt.putLong("elapsed_ms", SystemClock.elapsedRealtime() - started)
        finish(Activity.RESULT_CANCELED, receipt)
    }

    private fun checkOffline(ctx: Context) {
        check(Settings.Global.getInt(ctx.contentResolver, Settings.Global.AIRPLANE_MODE_ON, 0) == 1)
        val manager = checkNotNull(ctx.getSystemService(ConnectivityManager::class.java))
        check(manager.activeNetwork == null)
    }

    private companion object {
        const val EXPECTED_SHA = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
    }
}
