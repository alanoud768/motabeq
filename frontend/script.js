const sendBtn = document.querySelector(".send-btn");
const sendHeroBtn = document.querySelector(".send-hero-btn");
const textarea = document.querySelector("textarea");
const messages = document.querySelector(".messages");

const uploadPdfBtn = document.getElementById("uploadPdfBtn");
const pdfFileInput = document.getElementById("pdfFileInput");

const GREETING_PATTERNS = [
  /^\s*(hi|hello|hey|hola)\s*$/i,
  /^\s*(مرحبا|اهلا|أهلا|هلا|السلام عليكم|سلام|هاي)\s*$/i
];

if (sendHeroBtn) {
  sendHeroBtn.addEventListener("click", () => {
    textarea.focus();
    sendBtn.click();
  });
}

sendBtn.addEventListener("click", async () => {
  const userText = textarea.value.trim();
  if (!userText) return;

  addMessage(userText, "user");
  textarea.value = "";

  if (isGreetingInput(userText)) {
    addMessage(
      "أهلاً بك. يسعدني مساعدتك في مراجعة العقد. أرسل نص العقد أو ارفع ملف PDF، ويمكنني أيضاً شرح بند محدد بلغة واضحة ومهنية.",
      "bot"
    );
    return;
  }

  const loadingMsg = addMessage("جاري تحليل النص...", "bot");

  try {
    const response = await fetch("/analyze", {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify({ text: userText })
    });

    if (!response.ok) {
      throw new Error(`Request failed with status ${response.status}`);
    }

    const data = await response.json();
    loadingMsg.remove();

    updateSidebar(data);
    addMessage(formatResponse(data), "bot", true);
  } catch (error) {
    loadingMsg.remove();
    addMessage("حدث خطأ أثناء الاتصال بالخادم.", "bot");
    console.error(error);
  }
});

uploadPdfBtn.addEventListener("click", () => {
  pdfFileInput.click();
});

pdfFileInput.addEventListener("change", async () => {
  const file = pdfFileInput.files[0];
  if (!file) return;

  addMessage(`تم اختيار الملف: ${file.name}`, "user");
  const loadingMsg = addMessage("جاري رفع الملف وتحليله...", "bot");

  try {
    const formData = new FormData();
    formData.append("file", file);

    const response = await fetch("/upload-pdf", {
      method: "POST",
      body: formData
    });

    if (!response.ok) {
      throw new Error(`Request failed with status ${response.status}`);
    }

    const data = await response.json();
    loadingMsg.remove();

    if (data.analysis_result) {
      updateSidebar(data.analysis_result);
      addMessage(formatResponse(data.analysis_result), "bot", true);
    } else {
      addMessage("تم رفع الملف، لكن لم يكتمل التحليل بشكل صالح.", "bot");
      console.log(data);
    }
  } catch (error) {
    loadingMsg.remove();
    addMessage("حدث خطأ أثناء رفع ملف العقد.", "bot");
    console.error(error);
  }

  pdfFileInput.value = "";
});

function addMessage(text, sender, isHtml = false) {
  const msg = document.createElement("div");
  msg.classList.add("message");

  if (sender === "user") {
    msg.classList.add("user-message");
  } else {
    msg.classList.add("bot-message");
    if (isHtml) {
      msg.classList.add("result-message");
    }
  }

  if (isHtml) {
    msg.innerHTML = text;
  } else {
    msg.innerHTML = `<p>${text}</p>`;
  }

  messages.appendChild(msg);
  messages.scrollTop = messages.scrollHeight;
  return msg;
}

function isGreetingInput(text) {
  return GREETING_PATTERNS.some((pattern) => pattern.test(text));
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatExposure(value) {
  const text = String(value ?? "").trim();
  return text || "يتطلب التقدير المالي الأولي مزيداً من المعلومات";
}

function formatResponse(data) {
  const debugError = data.debug_error
    ? `
      <div class="result-note">
        <strong>ملاحظة تقنية:</strong>
        <span>${escapeHtml(data.debug_error)}</span>
      </div>
    `
    : "";

  return `
    <div class="result-card">
      <div class="result-metrics result-metrics-four">
        <div class="result-metric">
          <span>نسبة الامتثال</span>
          <strong>${Number(data.compliance) || 0}%</strong>
        </div>
        <div class="result-metric">
          <span>المحتوى المحلي</span>
          <strong>${Number(data.local_content) || 0}%</strong>
        </div>
        <div class="result-metric">
          <span>درجة المخاطر</span>
          <strong>${Number(data.risk_score) || 0}/100</strong>
        </div>
        <div class="result-metric result-metric-wide">
          <span>التقدير المالي الأولي</span>
          <strong class="exposure-text">${escapeHtml(formatExposure(data.financial_risk))}</strong>
        </div>
      </div>

      <div class="result-section">
        <h3>الملاحظة الرئيسية</h3>
        <p>${escapeHtml(data.issue)}</p>
      </div>

      <div class="result-section">
        <h3>التحليل المختصر</h3>
        <p>${escapeHtml(data.analysis)}</p>
      </div>

      <div class="result-section suggestion-section">
        <h3>الصياغة المقترحة</h3>
        <p>${escapeHtml(data.suggestion)}</p>
      </div>

      ${debugError}
    </div>
  `;
}

function updateSidebar(data) {
  const sidebar = document.getElementById("summarySidebar");
  const layout = document.getElementById("mainLayout");

  if (sidebar) {
    sidebar.style.display = "flex";
  }

  if (layout) {
    layout.classList.add("with-summary");
  }

  const metricBoxes = document.querySelectorAll(".metric-box strong");
  if (metricBoxes.length >= 4) {
    metricBoxes[0].textContent = `${Number(data.compliance) || 0}%`;
    metricBoxes[1].textContent = `${Number(data.local_content) || 0}%`;
    metricBoxes[2].textContent = `${Number(data.risk_score) || 0}/100`;
    metricBoxes[3].textContent = formatExposure(data.financial_risk);
  }

  const alertBoxes = document.querySelectorAll(".alert-box");
  if (alertBoxes.length >= 2) {
    alertBoxes[0].innerHTML = `
      <h3>الملاحظة الرئيسية</h3>
      <p>${escapeHtml(data.issue)}</p>
    `;

    alertBoxes[1].innerHTML = `
      <h3>التحليل والأثر</h3>
      <p>${escapeHtml(data.analysis)}</p>
    `;
  }
}
