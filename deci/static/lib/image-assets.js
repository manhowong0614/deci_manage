const atlas = typeof document === 'undefined' ? {} : JSON.parse(document.querySelector('#atlas-images')?.textContent || '{}')

export function atlasImage(name) {
  const file = name + '.png'
  return atlas[file] || '/deci/static/assets/atlas/' + file
}
