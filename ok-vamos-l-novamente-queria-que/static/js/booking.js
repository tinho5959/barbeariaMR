const barberSelect = document.querySelector("#barberSelect");
const scheduleBox = document.querySelector("#scheduleBox");

function renderSchedule() {
    const barberId = Number(barberSelect.value);
    const items = (window.schedules || []).filter((item) => item.barber_id === barberId);
    if (!items.length) {
        scheduleBox.textContent = "Nenhum horário cadastrado para esse barbeiro.";
        return;
    }
    scheduleBox.innerHTML = items
        .map((item) => `<span>${item.weekday}: ${item.start_time} até ${item.end_time}</span>`)
        .join("");
}

barberSelect?.addEventListener("change", renderSchedule);
