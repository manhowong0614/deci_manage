const questions = document.querySelector('#questions');
const template = document.querySelector('#question-template');
let nextRow = questions.children.length + 1;
function numberQuestions() {
  Array.from(questions.children).forEach((row, index) => { row.querySelector('[data-number]').textContent = index + 1; });
}
document.querySelector('#add-question').addEventListener('click', () => {
  if (questions.children.length >= 40) return;
  const node = template.content.cloneNode(true);
  node.querySelectorAll('[name]').forEach(input => {
    input.name = input.name.replace('__ROW__', nextRow);
    if (input.name === 'question_row') input.value = nextRow;
  });
  nextRow += 1;
  questions.append(node);
  numberQuestions();
  questions.lastElementChild.querySelector('textarea').focus();
});
questions.addEventListener('click', event => {
  const button = event.target.closest('[data-remove]');
  if (button) { button.closest('fieldset').remove(); numberQuestions(); }
});
