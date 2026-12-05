class Sensor:

    def __init__(self, sensor_id, bin_object):
        self.sensor_id = sensor_id
        self.bin = bin_object

    def measure_fill_level(self):
        """
        Retourne le dernier niveau de remplissage
        connu pour le bac associé au capteur.
        """
        return self.bin.fill_level
