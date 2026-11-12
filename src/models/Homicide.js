const { DataTypes } = require('sequelize');

module.exports = (sequelize) => {
  const Homicide = sequelize.define('Homicide', {
    gid: {
      type: DataTypes.INTEGER,
      primaryKey: true,
      autoIncrement: true
    },
    incident_d: {
      type: DataTypes.DATEONLY,
      allowNull: true
    },
    borough: {
      type: DataTypes.STRING(50),
      allowNull: true
    },
    weapon: {
      type: DataTypes.STRING(50),
      allowNull: true
    },
    geom: {
      type: DataTypes.GEOMETRY('POINT', 26918),
      allowNull: true
    }
  }, {
    tableName: 'nyc_homicides',
    timestamps: false
  });

  return Homicide;
};
