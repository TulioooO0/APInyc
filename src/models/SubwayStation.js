const { DataTypes } = require('sequelize');

module.exports = (sequelize) => {
  const SubwayStation = sequelize.define('SubwayStation', {
    gid: {
      type: DataTypes.INTEGER,
      primaryKey: true,
      autoIncrement: true
    },
    name: {
      type: DataTypes.STRING(255),
      allowNull: true
    },
    borough: {
      type: DataTypes.STRING(50),
      allowNull: true
    },
    routes: {
      type: DataTypes.STRING(100),
      allowNull: true
    },
    geom: {
      type: DataTypes.GEOMETRY('POINT', 26918),
      allowNull: true
    }
  }, {
    tableName: 'nyc_subway_stations',
    timestamps: false
  });

  return SubwayStation;
};
