import books from '../textbooks/catalog.js'
function available(stage){return books.filter(b=>b.stage===stage)}
function selected(d,stage){const options=available(stage);return options.find(b=>b.id===(d.books||{})[stage])||null}
function unit(d,b){return b.units.find(u=>u.id===(d.bookUnits||{})[b.id])||b.units[0]}
export default {available,selected,unit}
