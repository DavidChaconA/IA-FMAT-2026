# Reporte — Ejercicio 10: YOLO

Corrí la libreta en Colab con GPU T4. Primero dejé las imágenes originales y el entrenamiento de 3 épocas como venían. En la foto de Zidane, YOLO encontró dos personas y una corbata. En la del autobús encontró el bus y cuatro personas.

Luego probé una foto de Darknet con un perro, una bicicleta y una camioneta al fondo. En la predicción por comando, YOLO detectó `dog` (0.91), `bicycle` (0.89) y `car` (0.53). En la predicción con Python detectó `dog` (0.94), `bicycle` (0.77) y `truck` (0.74). En los dos casos salieron tres cajas.

No faltó ninguno de los tres objetos principales, pero sí cambió la etiqueta de la camioneta: el comando la llamó `car` y Python la llamó `truck`. Como está lejos y un poco tapada por las hojas, eso podría influir, aunque no puedo asegurarlo solo con esta imagen. También hay una diferencia en los modelos usados: el comando carga `yolov8n.pt` y la variable `model` de Python ya pasó por las tres épocas de entrenamiento.

Entonces sí coincidieron en detectar al perro, la bicicleta y el vehículo, pero no en la clase del vehículo ni en los valores de confianza. Me pareció interesante que reconocer el mismo objeto no siempre significa ponerle el mismo nombre.

Foto utilizada: https://github.com/pjreddie/darknet/blob/master/data/dog.jpg
