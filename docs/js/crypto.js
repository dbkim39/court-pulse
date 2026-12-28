/**
 * Browser Web Crypto API decryption matching scripts/crypto_util.py (AES-256-GCM + PBKDF2-SHA256).
 */
(function (global) {
  function b64ToBytes(b64) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) {
      bytes[i] = bin.charCodeAt(i);
    }
    return bytes;
  }

  async function decryptEnvelope(envelope, passcode) {
    if (!envelope || envelope.v !== 1) {
      throw new Error("Unsupported encrypted feed format.");
    }
    if (!passcode || !passcode.trim()) {
      throw new Error("Passcode is required.");
    }

    const enc = new TextEncoder();
    const salt = b64ToBytes(envelope.salt);
    const iv = b64ToBytes(envelope.iv);
    const ct = b64ToBytes(envelope.ct);
    const iterations = Number(envelope.iter) || 210000;

    const baseKey = await crypto.subtle.importKey(
      "raw",
      enc.encode(passcode),
      { name: "PBKDF2" },
      false,
      ["deriveKey"]
    );

    const aesKey = await crypto.subtle.deriveKey(
      {
        name: "PBKDF2",
        salt,
        iterations,
        hash: "SHA-256",
      },
      baseKey,
      { name: "AES-GCM", length: 256 },
      false,
      ["decrypt"]
    );

    let plainBuf;
    try {
      plainBuf = await crypto.subtle.decrypt({ name: "AES-GCM", iv }, aesKey, ct);
    } catch (_) {
      throw new Error("Incorrect passcode.");
    }

    const text = new TextDecoder().decode(plainBuf);
    return JSON.parse(text);
  }

  global.CourtCrypto = { decryptEnvelope };
})(window);
