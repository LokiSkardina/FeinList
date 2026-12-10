"use strict";

// Native Chromium validation uses the Windows language unless a message is set.
// Set it before hover/focus as well as submission, including dynamically added fields.
const englishValidationMessages = new WeakMap();
function englishFieldValidation(field) {
  if (!(field instanceof HTMLInputElement || field instanceof HTMLSelectElement || field instanceof HTMLTextAreaElement) || !field.willValidate) return;
  const previous = englishValidationMessages.get(field);
  if (previous && field.validationMessage === previous) field.setCustomValidity("");
  englishValidationMessages.delete(field);
  if (field.validity.customError) return; // Keep the existing English domain validation.
  const validity = field.validity;
  let message = "";
  if (validity.valueMissing) message = field.id === "add-name" ? window.FeinListText.requiredTitle : "Please fill out this field.";
  else if (validity.badInput) message = "Enter a valid number.";
  else if (validity.typeMismatch) message = field.type === "email" ? "Enter a valid email address." : "Enter a valid URL.";
  else if (validity.patternMismatch) message = field.id === "add-year" ? "Enter a year from 1800 to 2100 or leave it blank." : "Enter a value in the requested format.";
  else if (validity.rangeUnderflow) message = "Enter a value of at least " + field.min + ".";
  else if (validity.rangeOverflow) message = "Enter a value no greater than " + field.max + ".";
  else if (validity.stepMismatch) message = "Enter a valid value for this field.";
  else if (validity.tooLong) message = "Use no more than " + field.maxLength + " characters.";
  else if (validity.tooShort) message = "Use at least " + field.minLength + " characters.";
  if (message) {
    field.setCustomValidity(message);
    englishValidationMessages.set(field, message);
  }
}
for (const event of ["mouseover", "focusin", "input", "change", "invalid"]) {
  document.addEventListener(event, event => englishFieldValidation(event.target), true);
}
document.querySelectorAll("input, select, textarea").forEach(englishFieldValidation);
