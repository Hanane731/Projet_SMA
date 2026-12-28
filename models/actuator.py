class Actuator:
    """
    Actionneur du camion : il execute la commande de tournee (depart
    vers les bacs, retour au depot). Actif quand le camion roule.
    Son etat reel est publie sur fleet/truck/{id}/status.
    """


    def __init__(self, actuator_id):
        self.actuator_id = actuator_id
        self.active = False

    def activate(self):
        self.active = True

    def deactivate(self):
        self.active = False

    def get_status(self):
        return self.active
