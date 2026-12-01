#!/usr/bin/env python3
# Generates a single APK project from the original llama.cpp Android example.
# No paid API keys, remote inference, or secondary app are required.
import argparse,re,shutil
from pathlib import Path

p=argparse.ArgumentParser()
p.add_argument('--engine', required=True, type=Path)
p.add_argument('--model', required=True, type=Path)
a=p.parse_args()
repo=Path(__file__).resolve().parent
app=a.engine/'examples/llama.android/app'
assert app.is_dir(), 'Missing official llama.cpp Android sample checkout'
assert a.model.is_file() and a.model.stat().st_size>350_000_000, 'Missing/partial Qwen GGUF file'
with a.model.open('rb') as f: assert f.read(4)==b'GGUF', 'Wrong model format'
assets=app/'src/main/assets'
assets.mkdir(parents=True,exist_ok=True)
# Copying into the APK is intentional: works without downloads on the phone.
shutil.copyfile(a.model, assets/'qwen.gguf')

kt=app/'src/main/java/com/example/llama/MainActivity.kt'
s=kt.read_text(encoding='utf-8')
old='''        lifecycleScope.launch(Dispatchers.Default) {
            engine = AiChat.getInferenceEngine(applicationContext)
        }'''
# Whitespace-independent insertion against the official sample.
pattern=r'lifecycleScope\.launch\(Dispatchers\.Default\)\s*\{\s*engine\s*=\s*AiChat\.getInferenceEngine\(applicationContext\)\s*\}'
found=re.search(pattern,s)
if not found:
    raise RuntimeError('Upstream Android MainActivity changed; cannot safely inject model initialization')
replacement='''lifecycleScope.launch(Dispatchers.IO) {
            try {
                // Instantiate the native llama.cpp engine in this same APK.
                engine = AiChat.getInferenceEngine(applicationContext)
                val dir = File(filesDir, "models").apply { mkdirs() }
                val target = File(dir, "qwen.gguf")
                if (!target.isFile || target.length() < 350_000_000L) {
                    val free = android.os.StatFs(filesDir.absolutePath).availableBytes
                    if (free < 550_000_000L) {
                        error("Недостаточно свободного места. Освободите минимум 550 МБ.")
                    }
                    val part = File(dir, "qwen.gguf.partial")
                    try {
                        assets.open("qwen.gguf").use { input ->
                            part.outputStream().buffered().use { output ->
                                input.copyTo(output, bufferSize = 1024 * 1024)
                            }
                        }
                        if (part.length() < 350_000_000L) error("Встроенная модель неполная")
                        if (!part.renameTo(target)) error("Не удалось сохранить модель")
                    } finally {
                        if (part.exists()) part.delete()
                    }
                }
                engine.loadModel(target.absolutePath)
                withContext(Dispatchers.Main) {
                    isModelReady = true
                    ggufTv.text = "✦ Свой AI · Qwen 0,5B · без интернета"
                    userInputEt.hint = "Задайте вопрос на русском языке"
                    userInputEt.isEnabled = true
                    userActionFab.setImageResource(R.drawable.outline_send_24)
                    userActionFab.isEnabled = true
                }
            } catch (e: Exception) {
                withContext(Dispatchers.Main) {
                    ggufTv.text = "Ошибка локальной модели: ${e.message}"
                    userInputEt.hint = "Модель не запустилась"
                    userActionFab.isEnabled = false
                }
            }
        }'''
s=s[:found.start()]+replacement+s[found.end():]
# No requirement to open a separate app or manually import a model.
s=s.replace('''        // Arm AI Chat initialization''','''        ggufTv.text = "Распаковываю встроенную модель Qwen..."
        userInputEt.isEnabled = false
        userActionFab.isEnabled = false
        // Arm AI Chat initialization''',1)
# If the button is tapped before loading, display instructions instead of model selector.
s=s.replace('getContent.launch(arrayOf("*/*"))','Toast.makeText(this, "Модель ещё загружается", Toast.LENGTH_SHORT).show()')
s=s.replace('        engine.destroy()', '        if (::engine.isInitialized) engine.destroy()')
kt.write_text(s,encoding='utf-8')

# Rewrite package ID without changing the upstream JNI bridge class names.
gradle=app/'build.gradle.kts'
g=gradle.read_text(encoding='utf-8')
assert 'applicationId = "com.example.llama.aichat"' in g
g=g.replace('applicationId = "com.example.llama.aichat"','applicationId = "com.svoyai.embedded"')
g=g.replace('versionName = "1.0"','versionName = "2.0-offline"')
# GGUF stays uncompressed in the ZIP, so it can be copied fast at first launch.
g+='\nandroid { androidResources { noCompress += "gguf" } }\n'
gradle.write_text(g,encoding='utf-8')

# Replace the launcher icon in all density folders without touching other assets.
res=app/'src/main/res'
for density in ('mdpi','hdpi','xhdpi','xxhdpi','xxxhdpi'):
    folder=res/f'mipmap-{density}'
    folder.mkdir(parents=True,exist_ok=True)
    # Upstream llama.cpp includes .webp launcher icons. Android treats e.g.
    # ic_launcher.png and ic_launcher.webp as the SAME resource name,
    # so both formats cannot coexist in the same mipmap density folder.
    for old_icon in folder.iterdir():
        if old_icon.is_file() and old_icon.stem in ('ic_launcher', 'ic_launcher_round') and old_icon.suffix.lower() in ('.webp', '.png', '.xml'):
            old_icon.unlink()
    for filename in ('ic_launcher.png','ic_launcher_round.png'):
        shutil.copyfile(repo/'mipmap'/f'{density}.png', folder/filename)
# Android 8+ adaptive icon XML would override the purple star PNG.
for path in (res/'mipmap-anydpi-v26').glob('ic_launcher*.xml'):
    path.unlink()
# Force launcher to use the bitmap, not an adaptive foreground from the old sample.
manifest=app/'src/main/AndroidManifest.xml'
m=manifest.read_text(encoding='utf-8')
assert '<application' in m
m=re.sub(r'android:icon="[^"]*"','android:icon="@mipmap/ic_launcher"',m,count=1)
m=re.sub(r'android:roundIcon="[^"]*"','android:roundIcon="@mipmap/ic_launcher_round"',m,count=1)
# No remote model requests after APK installation.
m=m.replace('<uses-permission android:name="android.permission.INTERNET" />','')
manifest.write_text(m,encoding='utf-8')
# Manifest app label is a string resource.
strings=res/'values/strings.xml'
if strings.exists():
    t=strings.read_text(encoding='utf-8')
    t=re.sub(r'(<string name="app_name">).*?(</string>)',r'\1Свой AI — Офлайн\2',t,count=1)
    strings.write_text(t,encoding='utf-8')
print('App now bundles model, uses native llama.cpp, and retains purple star icon')
