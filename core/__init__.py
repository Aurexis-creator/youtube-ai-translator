"""Core translation engine of YouTube AI Translator.

The core package is provider-independent: it defines the audio pipeline,
the transcription/translation abstractions, the rolling context manager and
the subtitle event model. Concrete AI providers live in the ``providers``
package and are injected at runtime.
"""

__version__ = "0.1.0"
