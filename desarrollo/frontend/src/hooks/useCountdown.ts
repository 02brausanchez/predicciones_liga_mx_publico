import { useEffect, useState } from "react";

export interface Countdown {
  totalSeconds: number;
  hours: number;
  minutes: number;
  seconds: number;
  closed: boolean;
  formatted: string;
}

export function calculateCountdown(
  deadline: string | number | Date,
  currentTime = Date.now(),
): Countdown {
  const deadlineMs =
    deadline instanceof Date ? deadline.getTime() : new Date(deadline).getTime();
  const totalSeconds = Math.max(0, Math.ceil((deadlineMs - currentTime) / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  const pad = (value: number) => value.toString().padStart(2, "0");

  return {
    totalSeconds,
    hours,
    minutes,
    seconds,
    closed: totalSeconds === 0,
    formatted: `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`,
  };
}

export function useCountdown(deadline: string | number | Date): Countdown {
  const [currentTime, setCurrentTime] = useState(() => Date.now());

  useEffect(() => {
    setCurrentTime(Date.now());
    const timer = window.setInterval(() => setCurrentTime(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [deadline]);

  return calculateCountdown(deadline, currentTime);
}
