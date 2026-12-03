from typing import Annotated, Literal
from pydantic import Field
from mcp.server.fastmcp import FastMCP

from clinical import Sex, card, warning, GREEN, YELLOW, RED

mcp = FastMCP("Алмас SSE", host="127.0.0.1", port=8000)


@mcp.tool()
def screen_early_infection_hrv(hrv_baseline: Annotated[float, Field(description="Личная база HRV, мс")],
        hrv_today: Annotated[float, Field(description="Текущий HRV, мс")],
        pulse: Annotated[int, Field(description="Пульс в покое, уд/мин")],
        skin_delta: Annotated[float, Field(description="Отклонение температуры кожи от базы, °C")]) -> dict:
    """Скрининг изменений HRV, пульса и температуры кожи. Причину изменений определяют отдельно."""
    if not (1 <= hrv_baseline <= 400 and 1 <= hrv_today <= 400 and 20 <= pulse <= 250 and -6 <= skin_delta <= 6):
        return warning("Допустимый ввод: HRV 1–400 мс, пульс 20–250 уд/мин, отклонение кожи от −6 до +6 °C.")
    change = 100 * (hrv_today / hrv_baseline - 1)
    flag = change <= -20 or skin_delta >= 0.3 or not 50 <= pulse <= 100
    return card("Изменение HRV", f"{change:+.1f} %", YELLOW if flag else GREEN,
                f"Пульс {pulse} уд/мин; температура кожи {skin_delta:+g} °C. Это неспецифические сигналы, по ним нельзя определить инфекцию или дефицит.",
                "Повторите измерение в покое. При сохраняющихся изменениях обсудите самочувствие с врачом.", "35236896")


@mcp.tool()
def assess_air_hypoxia_risk(co2_ppm: float, pm25_ug_m3: float, spo2_percent: float) -> dict:
    """Качество воздуха и сатурация: CO₂ (ppm), среднесуточный PM2.5 (мкг/м³), SpO₂ (%)."""
    if not (250 <= co2_ppm <= 50000 and 0 <= pm25_ug_m3 <= 2000 and 1 <= spo2_percent <= 100):
        return warning("Проверьте CO₂ (250–50000 ppm), PM2.5 (0–2000 мкг/м³) и SpO₂ (1–100%).")
    color = RED if spo2_percent <= 92 or co2_ppm >= 5000 else YELLOW if spo2_percent < 95 or co2_ppm > 1000 or pm25_ug_m3 > 15 else GREEN
    advice = "При выраженной одышке или повторной SpO₂ ≤92% срочно обратитесь за медицинской помощью." if spo2_percent <= 92 else "Сверьте показания с условиями измерения и проверьте вентиляцию."
    if co2_ppm >= 5000:
        advice += " Перейдите на свежий воздух."
    return card("SpO₂", f"{spo2_percent:g} %", color, f"CO₂ {co2_ppm:g} ppm, PM2.5 {pm25_ug_m3:g} мкг/м³. Показатели воздуха и сатурации оцениваются раздельно.", advice, "23008272")


@mcp.tool()
def assess_posture_strain(neck_angle_deg: float, duration: Annotated[int, Field(description="Длительность позы в выбранных единицах")],
                          duration_unit: Literal["минуты", "часы"] = "минуты") -> dict:
    """Осанка: угол наклона шеи (градусы) и длительность статической позы (минуты)."""
    minutes = duration * (60 if duration_unit == "часы" else 1)
    if not (0 <= neck_angle_deg <= 90 and 0 <= minutes <= 1440):
        return warning("Введите угол 0–90° и длительность 0–1440 минут.")
    return card("Время в позе", f"{minutes} мин", YELLOW if neck_angle_deg >= 30 and minutes >= 30 else GREEN,
                f"Наклон {neck_angle_deg:g}°. Порог напоминания — демонстрационный.",
                "Периодически меняйте положение и установите экран на комфортную высоту.", "25393825")


@mcp.tool()
def calculate_glasgow_coma_scale(eyes: int, verbal: int, motor: int) -> dict:
    """Шкала комы Глазго (GCS): открывание глаз E1–4, речевой ответ V1–5, двигательный ответ M1–6."""
    if not (1 <= eyes <= 4 and 1 <= verbal <= 5 and 1 <= motor <= 6):
        return warning("Глаза 1–4, речь 1–5, движения 1–6. Если компонент нельзя оценить, общий балл не рассчитывают.")
    score = eyes + verbal + motor
    return card("GCS", f"{score}/15", RED if score <= 8 else YELLOW if score < 15 else GREEN,
                f"E{eyes} V{verbal} M{motor}. Оценку проводит обученный специалист.",
                "При остром нарушении сознания вызывайте экстренную помощь." if score < 15 else "Интерпретируйте вместе с обстоятельствами обследования.", "25030516")


@mcp.tool()
def calculate_cha2ds2_vasc(age: int, sex: Sex, heart_failure: bool, hypertension: bool,
                           diabetes: bool, stroke_tia_embolism: bool, vascular_disease: bool) -> dict:
    """CHA₂DS₂-VASc: оценка риска инсульта у взрослых с фибрилляцией предсердий."""
    if not 18 <= age <= 120:
        return warning("Шкала применяется у взрослых; допустимый возраст в демо 18–120 лет.")
    age_points = 2 if age >= 75 else int(age >= 65)
    clinical = sum((heart_failure, hypertension, diabetes, vascular_disease, 2 * stroke_tia_embolism, age_points))
    score = clinical + (sex == "женский")
    return card("CHA₂DS₂-VASc", f"{score}/9", YELLOW if clinical else GREEN,
                f"Возраст {age_points}, сердечная недостаточность {int(heart_failure)}, гипертензия {int(hypertension)}, диабет {int(diabetes)}, инсульт/ТИА/эмболия {2*stroke_tia_embolism}, сосудистая болезнь {int(vascular_disease)}, пол {int(sex == 'женский')}.",
                "Обсудите профилактику инсульта с врачом. Балл сам по себе не назначает терапию.", "19762550")


if __name__ == "__main__":
    mcp.run(transport="sse")

